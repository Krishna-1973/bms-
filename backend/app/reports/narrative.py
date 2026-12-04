"""AI-drafted narrative blocks for the reports.

The model refers to figures only through placeholders ({key}) that are filled from the engine result here; a draft that
writes a number, uses an unknown placeholder, claims compliance or cites a quote that is not in the excerpts is sent back
and, after the retry limit, dropped. The quality-review prompt then reads the filled text against the same facts; a
critical issue drops the block. A dropped or unavailable block is shown as "not generated", never replaced by other
text."""
from __future__ import annotations

import logging
import re
import uuid
from dataclasses import dataclass, field

from markupsafe import Markup, escape
from sqlalchemy.orm import Session

from ..ai import citations, retrieval, structured
from ..ai.schemas import NarrativeResponse, ReviewResponse
from ..core.config import get_settings

log = logging.getLogger("bvd.narrative")
_PLACEHOLDER = re.compile(r"\{\{?\s*([a-z][a-z0-9_]*)\s*\}?\}")
# \b: with re.I a bare "S" (strategy S12) or "AS" otherwise matched the end of any word ("saves 108", "has 25")
_ALLOWED_NUMBERS = re.compile(r"(?:\b(?:Guideline|Standard|DA|G|ISO|AS|NZS|EN|BS|Section|section|clause|Clause|strategy|Strategy|"
                              r"Phase|phase|S)|§|#)\s?\d[\d.]*|\d{4}-\d{4}|ASHRAE\s+\d+(?:\.\d+)?|62\.1|90\.1|"
                              r"/\s?100\b|\bout of 100\b|"
                              # clock times from the manual's schedule ("7:00am to 6:00pm") are not engine figures
                              r"\b\d{1,2}[:.]\d{2}\s?(?:am|pm)?\b|\b\d{1,2}\s?(?:am|pm)\b", re.I)
_NUMBER = re.compile(r"(?<![A-Za-z])\d[\d,]*(?:\.\d+)?\s*%?|[$£€¥₹]\s?\d")
_COMPLIANCE = re.compile(r"\b(compliant|complies|complying|in compliance|fully compliant|certif(?:ied|ies))\b", re.I)


@dataclass
class Block:
    status: str                      # ok | not_generated
    paragraphs: list[dict] = field(default_factory=list)   # {heading, html, citations}
    reason: str | None = None
    model: str | None = None
    task_ids: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"status": self.status, "paragraphs": [{**p, "html": str(p["html"])} for p in self.paragraphs],
                "reason": self.reason, "model": self.model, "task_ids": self.task_ids}


def _check_text(text: str, keys: set[str]) -> list[str]:
    errs = [f"unknown placeholder {{{k}}}; use only the placeholders given" for k in sorted(set(_PLACEHOLDER.findall(text)) - keys)]
    bare = _ALLOWED_NUMBERS.sub(" ", _PLACEHOLDER.sub(" ", text))
    nums = [m.strip() for m in _NUMBER.findall(bare) if m.strip()]
    if nums:
        errs.append(f"write figures only as placeholders, not as numbers ({', '.join(nums[:4])})")
    if _COMPLIANCE.search(text):
        errs.append("do not claim compliance or certification")
    return errs


def fill(text: str, values: dict[str, str]) -> Markup:
    """Escape the drafted text, then put the engine figures in place of the placeholders (bold).
    Avoids duplicate trailing units (e.g. '{eui} kWh/m²·yr' when {eui} already ends with 'kWh/m²·yr')."""
    out = []
    pos = 0
    for m in _PLACEHOLDER.finditer(text):
        out.append(str(escape(text[pos:m.start()])))
        val = values.get(m.group(1), "—")
        out.append(f"<b>{escape(val)}</b>")
        pos = m.end()
        # If the value already ends with a unit token (e.g. 'kWh/m²·yr', 'kWh', '%', 'stars'), skip an identical
        # unit immediately repeated after the placeholder.
        parts = val.rsplit(" ", 1)
        if len(parts) == 2 and parts[1]:
            unit = parts[1]
            tail = text[pos:]
            stripped = tail.lstrip(" ")
            if stripped.startswith(unit):
                after = stripped[len(unit):]
                if not after or not after[0].isalnum():
                    pos += len(tail) - len(after)
    out.append(str(escape(text[pos:])))
    return Markup("".join(out))


def draft(db: Session, *, task: str, building_id: uuid.UUID, building_name: str, framework: str, run_id: uuid.UUID,
          values: dict[str, str], descriptions: dict[str, str], gaps: list[str], query: str,
          project_id: uuid.UUID | None = None) -> Block:
    """One narrative block. values: placeholder -> formatted engine figure; descriptions: placeholder -> meaning."""
    if not get_settings().ai_enabled:
        return Block("not_generated", reason="AI is disabled (AI_ENABLED=false)")
    from ..ai.registry import status as ai_status
    st = ai_status()
    if not st.chat_available:
        return Block("not_generated", reason=st.reason or "No chat model available")
    hits = retrieval.budget(retrieval.search(db, building_id=building_id, query=query, project_id=project_id,
                                             frameworks=[framework], k=6), get_settings().ollama_num_ctx // 3)
    allowed = citations.hit_map(hits)
    keys = set(values)
    facts = "\n".join(f"{{{k}}} = {values[k]} — {descriptions.get(k, k)}" for k in sorted(values))

    def check(r: NarrativeResponse) -> list[str]:
        errs: list[str] = []
        for i, p in enumerate(r.paragraphs, 1):
            errs += [f"paragraph {i}: {e}" for e in _check_text(f"{p.heading} {p.text}", keys)]
            _, cerrs = citations.resolve(p.evidence, allowed)
            errs += [f"paragraph {i}: {e}" for e in cerrs]
        return errs

    label = "AIRAH DA28" if framework == "AIRAH" else "ASHRAE Guideline 36-2021" if framework == "G36" else framework
    gen = structured.generate(db, task, NarrativeResponse,
                              {"building_name": building_name, "framework": label, "facts": facts,
                               "gaps": "\n".join(f"- {g}" for g in gaps[:12]) or "- none",
                               "evidence": retrieval.format_evidence(hits)},
                              building_id=building_id, run_id=run_id, validate=check, meta={"report_block": task})
    if not gen.ok or gen.data is None:
        return Block("not_generated", reason=gen.error or gen.outcome, model=gen.model,
                     task_ids=[str(gen.task_id)] if gen.task_id else [])
    paras = []
    for p in gen.data.paragraphs:
        resolved, _ = citations.resolve(p.evidence, allowed)
        paras.append({"heading": p.heading, "html": fill(p.text, values),
                      "citations": [c.as_dict() | {"location": c.location} for c in resolved]})
    block = Block("ok", paragraphs=paras, model=gen.model, task_ids=[str(gen.task_id)] if gen.task_id else [])
    plain = "\n\n".join(re.sub(r"<[^>]+>", "", str(p["html"])) for p in paras)
    review = structured.generate(db, "quality_review", ReviewResponse,
                                 {"building_name": building_name, "framework": label,
                                  "facts": "\n".join(f"{descriptions.get(k, k)}: {values[k]}" for k in sorted(values)),
                                  "draft": plain}, building_id=building_id, run_id=run_id, meta={"report_block": task})
    if review.task_id:
        block.task_ids.append(str(review.task_id))
    if review.ok and review.data is not None:
        crit = [i for i in review.data.issues if i.severity == "critical"]
        if crit:
            return Block("not_generated", reason="Quality review found critical issues: " +
                         "; ".join(i.description for i in crit[:3]), model=gen.model, task_ids=block.task_ids)
    else:
        block.reason = "Quality review unavailable; the block passed the automatic checks only."
    return block
