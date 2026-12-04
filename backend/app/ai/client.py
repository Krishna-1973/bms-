"""HTTP clients for the chat and embedding models: the local Ollama server (/api/tags, /api/chat, /api/embed) and,
when AI_PROVIDER=groq is configured, Groq's OpenAI-compatible chat API. Without that setting nothing leaves this computer.
Embeddings are always local."""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from typing import Any

import httpx

from ..core.config import get_settings

log = logging.getLogger("bvd.ai")
_transport: httpx.BaseTransport | None = None
CLOUD_PREFIX = "groq:"  # ChatResult.model of a Groq answer, so ai_tasks and reports show where it came from


class AiUnavailable(RuntimeError):
    """The Ollama server or the needed model is not available."""


def set_transport(transport: httpx.BaseTransport | None) -> None:
    """Route all Ollama calls through this transport (tests use an httpx.MockTransport test double)."""
    global _transport
    _transport = transport
    from . import registry
    registry.clear_cache()


@dataclass
class ChatResult:
    content: str
    model: str
    prompt_tokens: int | None
    completion_tokens: int | None
    duration_ms: float


class OllamaClient:
    def __init__(self, base_url: str | None = None, timeout: float | None = None):
        s = get_settings()
        self.base_url = (base_url or s.ollama_base_url).rstrip("/")
        self.timeout = timeout or s.ollama_timeout_s

    def _client(self, timeout: float | None = None) -> httpx.Client:
        return httpx.Client(base_url=self.base_url, timeout=timeout or self.timeout, transport=_transport)

    def tags(self, timeout: float = 3.0) -> list[dict[str, Any]]:
        try:
            with self._client(timeout) as c:
                r = c.get("/api/tags")
                r.raise_for_status()
                return list(r.json().get("models") or [])
        except (httpx.HTTPError, ValueError) as e:
            raise AiUnavailable(f"Ollama is not reachable at {self.base_url}: {type(e).__name__}") from e

    def chat(self, model: str, messages: list[dict[str, str]], schema: dict | None = None,
             options: dict | None = None) -> ChatResult:
        s = get_settings()
        if s.cloud_chat and model == s.groq_model:
            try:
                return groq_chat(messages, schema)
            except AiUnavailable as e:
                # the local model answers instead, so a Groq outage or a used-up quota never stops the run
                from . import registry
                local = registry.status().local_chat_model
                if not local:
                    raise
                log.warning("groq failed, using the local model", extra={"error": str(e)[:300], "model": local})
                model = local
        body: dict[str, Any] = {"model": model, "messages": messages, "stream": False, "think": False,
                                "keep_alive": s.ollama_keep_alive,
                                "options": {"temperature": s.ai_temperature, "num_ctx": s.ollama_num_ctx,
                                            "num_predict": s.ollama_num_predict, **(options or {})}}
        if schema is not None:
            body["format"] = schema
        t0 = time.perf_counter()
        try:
            with self._client() as c:
                r = c.post("/api/chat", json=body)
                if r.status_code == 404:
                    raise AiUnavailable(f"Model {model} is not installed in Ollama")
                if r.status_code == 400 and "think" in r.text:
                    body.pop("think", None)
                    r = c.post("/api/chat", json=body)
                r.raise_for_status()
                data = r.json()
        except httpx.HTTPError as e:
            raise AiUnavailable(f"Ollama chat failed: {type(e).__name__}: {e}") from e
        except json.JSONDecodeError as e:
            raise AiUnavailable("Ollama returned a non-JSON response") from e
        return ChatResult(content=str((data.get("message") or {}).get("content") or ""), model=str(data.get("model") or model),
                          prompt_tokens=data.get("prompt_eval_count"), completion_tokens=data.get("eval_count"),
                          duration_ms=(time.perf_counter() - t0) * 1000)

    def embed(self, model: str, inputs: list[str]) -> list[list[float]]:
        s = get_settings()
        body: dict[str, Any] = {"model": model, "input": inputs, "truncate": False, "keep_alive": s.ollama_keep_alive}
        if s.ollama_embed_on_cpu:
            if len(inputs) == 1:
                # a search query (retrieval embeds one): fast enough on the CPU, and leaves the GPU to the chat model
                body["options"] = {"num_gpu": 0}
            else:
                # indexing a document: much faster on the GPU; stay loaded only between its batches, then free the GPU
                # for the chat model (0 reloaded the model for every batch of 16 chunks)
                body["keep_alive"] = "15s"
        try:
            with self._client() as c:
                r = c.post("/api/embed", json=body)
                if r.status_code == 404:
                    raise AiUnavailable(f"Embedding model {model} is not installed in Ollama")
                if r.status_code == 400:
                    detail = r.text.strip()[:200]
                    raise AiUnavailable(f"Embedding input rejected by {model} (truncation disabled): {detail}")
                r.raise_for_status()
                vecs = r.json().get("embeddings") or []
        except httpx.HTTPError as e:
            raise AiUnavailable(f"Ollama embed failed: {type(e).__name__}: {e}") from e
        if len(vecs) != len(inputs):
            raise AiUnavailable(f"Ollama returned {len(vecs)} embeddings for {len(inputs)} inputs")
        return [[float(x) for x in v] for v in vecs]


def _groq_schema_note(schema: dict) -> str:
    return ("\n\nReturn only JSON that matches this JSON Schema (no other text):\n"
            + json.dumps(schema, separators=(",", ":")))


def groq_chat(messages: list[dict[str, str]], schema: dict | None = None) -> ChatResult:
    """One answer from Groq (OpenAI-compatible /chat/completions). Structured answers use json_schema (best effort,
    because optional fields are not allowed in strict mode); a model that refuses json_schema gets json_object with the
    schema in the instructions. Thinking is off. A 429 waits the retry-after seconds, up to GROQ_MAX_WAIT_S in total.
    Raises AiUnavailable on anything else, and the caller falls back to the local model."""
    s = get_settings()
    msgs = [dict(m) for m in messages]
    body: dict[str, Any] = {"model": s.groq_model, "messages": msgs, "temperature": s.ai_temperature,
                            "max_completion_tokens": s.ollama_num_predict, "reasoning_effort": "none"}
    if schema is not None:
        body["response_format"] = {"type": "json_schema",
                                   "json_schema": {"name": "answer", "schema": schema, "strict": False}}
    headers = {"Authorization": f"Bearer {(s.groq_api_key or '').strip()}", "Content-Type": "application/json"}
    t0 = time.perf_counter()
    waited = 0.0
    try:
        with httpx.Client(base_url=s.groq_base_url.rstrip("/"), timeout=s.groq_timeout_s, transport=_transport) as c:
            for _ in range(8):
                r = c.post("/chat/completions", json=body, headers=headers)
                if r.status_code == 429:
                    try:
                        wait = float(r.headers.get("retry-after") or 5)
                    except ValueError:
                        wait = 5.0
                    if waited + wait > s.groq_max_wait_s:
                        raise AiUnavailable(f"Groq rate limit: retry after {wait:.0f} s")
                    time.sleep(wait)
                    waited += wait
                    continue
                if r.status_code == 400:
                    text = r.text.lower()
                    if "reasoning" in text and "reasoning_effort" in body:
                        body.pop("reasoning_effort")
                        continue
                    if schema is not None and ("json_schema" in text or "response_format" in text) \
                            and body.get("response_format", {}).get("type") == "json_schema":
                        body["response_format"] = {"type": "json_object"}
                        if msgs and msgs[0].get("role") == "system":
                            msgs[0]["content"] = msgs[0]["content"] + _groq_schema_note(schema)
                        else:
                            msgs.insert(0, {"role": "system", "content": _groq_schema_note(schema).strip()})
                        continue
                if r.status_code in (401, 403):
                    raise AiUnavailable("Groq refused the API key (check GROQ_API_KEY)")
                r.raise_for_status()
                data = r.json()
                break
            else:
                raise AiUnavailable("Groq did not answer after several attempts")
    except httpx.HTTPError as e:
        # the message names the URL and status only, never the key
        raise AiUnavailable(f"Groq chat failed: {type(e).__name__}") from e
    except json.JSONDecodeError as e:
        raise AiUnavailable("Groq returned a non-JSON response") from e
    choice = (data.get("choices") or [{}])[0]
    usage = data.get("usage") or {}
    return ChatResult(content=str((choice.get("message") or {}).get("content") or ""),
                      model=CLOUD_PREFIX + str(data.get("model") or s.groq_model),
                      prompt_tokens=usage.get("prompt_tokens"), completion_tokens=usage.get("completion_tokens"),
                      duration_ms=(time.perf_counter() - t0) * 1000)
