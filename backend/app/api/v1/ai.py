"""Local AI: availability, installed models, and building-scoped questions answered from the building's documents."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from ...ai import prompts, registry
from ...ai.chat import ask
from ...ai.client import AiUnavailable
from ...core.errors import AppError
from ...core.security import require_building_access
from ...models import AiTask, DocumentChunk
from ...processors import ocr
from ...repositories import BuildingRepository
from .deps import DB, ActorDep

router = APIRouter(prefix="/ai", tags=["ai"])


class AiUnavailableError(AppError):
    status, code = 503, "ai_unavailable"


class AiBusyError(AppError):
    status, code = 409, "ai_busy"


class ChatIn(BaseModel):
    building_id: uuid.UUID
    question: str = Field(min_length=3, max_length=2000)
    project_id: uuid.UUID | None = None
    framework: str | None = Field(default=None, pattern="^(AIRAH|G36)$")
    document_ids: list[uuid.UUID] | None = Field(default=None, max_length=50)


@router.get("/status", summary="Ollama availability, selected models, OCR and indexing status")
def ai_status(db: DB, actor: ActorDep, refresh: bool = Query(False, description="Probe Ollama now instead of using the 30 s cache"),
              building_id: uuid.UUID | None = Query(None)):
    st = registry.status(refresh=refresh).as_dict()
    st.pop("installed", None)
    st.pop("base_url", None)
    st["ocr_available"] = ocr.available()
    st["prompt_versions"] = prompts.versions()
    if building_id is not None:
        require_building_access(actor, building_id)
        BuildingRepository(db).get(building_id)
        total = int(db.scalar(select(func.count()).select_from(DocumentChunk).where(DocumentChunk.building_id == building_id)) or 0)
        emb = int(db.scalar(select(func.count()).select_from(DocumentChunk).where(
            DocumentChunk.building_id == building_id, DocumentChunk.embedding.is_not(None))) or 0)
        tasks = db.execute(select(AiTask.outcome, func.count()).where(AiTask.building_id == building_id)
                           .group_by(AiTask.outcome)).all()
        st["building"] = {"chunks": total, "embedded": emb, "ai_tasks": {o: int(n) for o, n in tasks}}
    return st


@router.get("/models", summary="Models installed in Ollama and the configured primary / fallback / embedding models")
def ai_models(refresh: bool = Query(False)):
    st = registry.status(refresh=refresh)
    return {"reachable": st.reachable, "configured": {"primary": st.primary_model, "fallback": st.fallback_model,
                                                      "embedding": st.embedding_model},
            "selected": {"chat": st.chat_model, "embedding": st.embedding_model if st.embedding_available else None},
            "installed": st.installed, "reason": st.reason}


@router.post("/chat", summary="Ask about one building; answered only from its documents, with checked citations")
def ai_chat(body: ChatIn, db: DB, actor: ActorDep):
    require_building_access(actor, body.building_id)
    b = BuildingRepository(db).get(body.building_id)
    from ...workers import tasks as worker_tasks
    if worker_tasks.ai_lane_busy_with_extraction():
        raise AiBusyError("AI busy", details={"status": "ai_busy", "message": "AI busy"})
    try:
        a = ask(db, b, body.question, project_id=body.project_id, framework=body.framework, document_ids=body.document_ids)
    except AiUnavailable as e:
        st = registry.status().as_dict()
        details = {k: st[k] for k in ("enabled", "reachable", "primary_model", "fallback_model", "chat_model", "reason")}
        raise AiUnavailableError(f"The local model is not available: {e}", details={"status": details}) from e
    return {"answer": a.answer, "citations": a.citations, "insufficient_evidence": a.insufficient_evidence, "model": a.model,
            "evidence_considered": a.evidence_considered, "passages": a.passages}
