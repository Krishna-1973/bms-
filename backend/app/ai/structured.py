"""Ask the local model for a structured (JSON) answer, validate it, and retry a limited number of times.

Each attempt is validated twice: against the Pydantic schema, then by the caller's checks (citations, known points,
known equipment...). The validation errors go back to the model with the request to correct them. After the retry limit
the response is rejected and nothing from it is used. Every call is logged in ai_tasks."""
from __future__ import annotations

import json
import logging
import re
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Generic, TypeVar

from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..models import AiTask
from . import prompts, registry
from .client import AiUnavailable, OllamaClient

log = logging.getLogger("bvd.ai")
T = TypeVar("T", bound=BaseModel)
Validator = Callable[[T], list[str]]


@dataclass
class Generation(Generic[T]):
    ok: bool
    outcome: str
    data: T | None = None
    model: str | None = None
    attempts: int = 0
    error: str | None = None
    errors: list[str] = field(default_factory=list)
    task_id: uuid.UUID | None = None


def _json_text(content: str) -> str:
    t = content.strip()
    m = re.match(r"^```(?:json)?\s*(.*?)\s*```$", t, re.S)
    return m.group(1) if m else t


def _pydantic_errors(e: ValidationError) -> list[str]:
    return [f"{'.'.join(str(x) for x in err.get('loc', ()))}: {err.get('msg')}" for err in e.errors()[:12]]


def generate(db: Session | None, task: str, schema: type[T], values: dict, *, building_id: uuid.UUID | None = None,  # noqa: UP047
             run_id: uuid.UUID | None = None, document_id: uuid.UUID | None = None,
             validate: Validator | None = None, meta: dict | None = None) -> Generation[T]:
    p = prompts.get(task)
    s = get_settings()
    t0 = time.perf_counter()
    gen: Generation[T] = Generation(ok=False, outcome="unavailable")
    tokens_in = tokens_out = 0
    try:
        model = registry.require_chat()
    except AiUnavailable as e:
        gen.error = str(e)
        _log(db, p, gen, building_id, run_id, document_id, t0, None, None, meta)
        return gen
    system, user = p.render(**values)
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    json_schema = schema.model_json_schema()
    client = OllamaClient()
    fallback = s.ollama_fallback_model
    tried_fallback = False
    max_attempts = 1 + s.ai_max_retries
    while gen.attempts < max_attempts:
        gen.attempts += 1
        try:
            r = client.chat(model, messages, schema=json_schema)
        except AiUnavailable as e:
            installed = {m.get("name") for m in registry.status().installed}
            if not tried_fallback and model != fallback and (fallback in installed or f"{fallback}:latest" in installed):
                log.warning("primary model failed, using fallback", extra={"model": model, "fallback": fallback})
                model, tried_fallback = fallback, True
                gen.attempts -= 1
                continue
            gen.outcome, gen.error = "error", str(e)
            break
        gen.model = r.model
        tokens_in += r.prompt_tokens or 0
        tokens_out += r.completion_tokens or 0
        errors: list[str]
        try:
            data = schema.model_validate(json.loads(_json_text(r.content)))
        except json.JSONDecodeError as e:
            errors, gen.outcome = [f"Response is not valid JSON: {e.msg} at position {e.pos}"], "invalid"
        except ValidationError as e:
            errors, gen.outcome = _pydantic_errors(e), "invalid"
        else:
            errors = validate(data) if validate else []
            if not errors:
                gen.ok, gen.outcome, gen.data, gen.errors = True, "ok", data, []
                break
            gen.outcome = "rejected"
        gen.errors = errors
        # Retry from the original request plus the reasons, without the rejected answer: appending a long (often
        # cut-off) answer filled the model context, so every retry was cut off again and took minutes.
        cut_off = gen.outcome == "invalid" and (r.completion_tokens or 0) > 0
        messages = [messages[0], {"role": "user", "content": user + "\n\nA previous answer was rejected:\n- "
                                  + "\n- ".join(e[:300] for e in errors[:8])
                                  + ("\nIt was not complete JSON: keep the answer shorter (fewer, shorter items)."
                                     if cut_off else "")
                                  + "\nReturn the corrected JSON only. Quotes must be copied exactly from the excerpts; "
                                    "use only the chunk ids, points and equipment given."}]
    if not gen.ok and gen.outcome in ("invalid", "rejected"):
        gen.error = f"Rejected after {gen.attempts} attempt(s): " + "; ".join(gen.errors[:5])
    _log(db, p, gen, building_id, run_id, document_id, t0, tokens_in or None, tokens_out or None, meta)
    return gen


def _log(db: Session | None, p: prompts.Prompt, gen: Generation, building_id: uuid.UUID | None, run_id: uuid.UUID | None,
         document_id: uuid.UUID | None, t0: float, tin: int | None, tout: int | None, meta: dict | None) -> None:
    if db is None:
        return
    # Added, not flushed: a flush would open a write transaction that stays open through the caller's next model call.
    row = AiTask(id=uuid.uuid4(), building_id=building_id, run_id=run_id, document_id=document_id, task=p.name,
                 prompt_version=p.version,
                 model=gen.model, outcome=gen.outcome, attempts=gen.attempts, prompt_tokens=tin, completion_tokens=tout,
                 duration_ms=round((time.perf_counter() - t0) * 1000, 1), error=(gen.error or None) and gen.error[:4000],
                 meta=meta or {})
    db.add(row)
    gen.task_id = row.id
