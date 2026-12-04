"""Questions about one building, answered only from that building's retrieved document excerpts, with citations that are
checked against the excerpts. Answers are not stored as findings."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from ..models import Building
from . import citations, retrieval, structured
from .client import AiUnavailable
from .schemas import ChatResponse


@dataclass
class ChatAnswer:
    answer: str
    citations: list[dict] = field(default_factory=list)
    insufficient_evidence: bool = False
    model: str | None = None
    evidence_considered: int = 0
    passages: list[dict] = field(default_factory=list)


def passage(h: retrieval.Hit) -> dict:
    c = h.chunk
    return {"chunk_id": str(c.id), "document_id": str(c.document_id), "document_name": h.document_name, "page": c.page,
            "sheet": c.sheet, "cell_range": c.cell_range, "section": c.section, "score": h.score, "text": c.text[:1200]}


def ask(db: Session, b: Building, question: str, *, project_id: uuid.UUID | None = None, framework: str | None = None,
        document_ids: list[uuid.UUID] | None = None) -> ChatAnswer:
    hits = retrieval.budget(retrieval.search(db, building_id=b.id, query=question, project_id=project_id,
                                             frameworks=[framework] if framework else None, document_ids=document_ids))
    if not hits:
        return ChatAnswer(answer="No indexed evidence in this building's documents matches the question. Upload or "
                                 "reprocess the relevant documents.", insufficient_evidence=True)
    allowed = citations.hit_map(hits)

    def check(r: ChatResponse) -> list[str]:
        _, errs = citations.resolve(r.citations, allowed)
        if not r.insufficient_evidence and not r.citations:
            errs.append("an answer needs at least one citation, or set insufficient_evidence to true")
        return errs

    gen = structured.generate(db, "chat", ChatResponse, {"building_name": b.name, "question": question,
                                                         "evidence": retrieval.format_evidence(hits)},
                              building_id=b.id, validate=check, meta={"question": question[:300], "hits": len(hits)})
    if gen.outcome in ("unavailable", "error"):
        raise AiUnavailable(gen.error or "AI unavailable")
    if not gen.ok or gen.data is None:
        return ChatAnswer(answer="The model's answer could not be grounded in the excerpts and was rejected. The most "
                                 "relevant passages are listed instead.", insufficient_evidence=True, model=gen.model,
                          evidence_considered=len(hits), passages=[passage(h) for h in hits])
    resolved, _ = citations.resolve(gen.data.citations, allowed)
    return ChatAnswer(answer=gen.data.answer, citations=[c.as_dict() | {"location": c.location} for c in resolved],
                      insufficient_evidence=gen.data.insufficient_evidence, model=gen.model, evidence_considered=len(hits),
                      passages=[passage(h) for h in hits])
