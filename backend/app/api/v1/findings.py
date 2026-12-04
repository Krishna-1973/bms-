"""Evidence layer of a run (strategy breakdown, clause findings, conflicts, gap categories), the categorised gap register,
the validated AI findings with their cited evidence, and imported requirement sets."""
from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query
from fastapi.responses import JSONResponse
from sqlalchemy import select

from ...core.config import get_settings
from ...core.database import on_commit
from ...core.errors import Conflict, NotFound
from ...core.security import require_building_access
from ...models import AiFinding, AnalysisRun, BuildingDocument, IdentifiedGap, RequirementSet
from ...repositories import AnalysisRepository, AuditRepository
from ...schemas.common import framework as framework_of
from ...schemas.findings import (
    EnrichAccepted,
    FindingOut,
    GapOut,
    RequirementImportIn,
    RequirementSetDetail,
    RequirementSetOut,
    RunEvidenceOut,
)
from ...services import project_service, requirements_service
from .deps import DB, ActorDep, BuildingDep

router = APIRouter(tags=["findings"])


def get_run(run_id: Annotated[uuid.UUID, Path(description="Analysis run id")], db: DB, actor: ActorDep) -> AnalysisRun:
    ar = AnalysisRepository(db).by_id(run_id)
    require_building_access(actor, ar.building_id)
    return ar


RunDep = Annotated[AnalysisRun, Depends(get_run)]


@router.get("/analysis/{run_id}/evidence", response_model=RunEvidenceOut, summary="Evidence layer of a run")
def run_evidence(ar: RunDep):
    return RunEvidenceOut(run_id=ar.id, framework=ar.framework, ai_status=ar.ai_status, ai_summary=ar.ai_summary or {},
                          evidence=ar.evidence or {})


@router.get("/analysis/{run_id}/gaps", response_model=list[GapOut], summary="Gap register of a run with categories")
def run_gaps(ar: RunDep, db: DB, category: str | None = Query(None, max_length=14),
             evidence_status: str | None = Query(None, max_length=20)):
    q = select(IdentifiedGap).where(IdentifiedGap.run_id == ar.id, IdentifiedGap.building_id == ar.building_id)
    if category:
        q = q.where(IdentifiedGap.category == category)
    if evidence_status:
        q = q.where(IdentifiedGap.evidence_status == evidence_status)
    return list(db.scalars(q.order_by(IdentifiedGap.seq)))


@router.get("/analysis/{run_id}/findings", response_model=list[FindingOut], summary="Validated AI findings of a run")
def run_findings(ar: RunDep, db: DB, severity: str | None = Query(None, max_length=14),
                 verification_status: str | None = Query(None, max_length=20),
                 reference: str | None = Query(None, max_length=120)):
    q = select(AiFinding).where(AiFinding.run_id == ar.id, AiFinding.building_id == ar.building_id)
    if severity:
        q = q.where(AiFinding.rule_severity == severity)
    if verification_status:
        q = q.where(AiFinding.verification_status == verification_status)
    if reference:
        q = q.where(AiFinding.requirement_reference == reference)
    return list(db.scalars(q.order_by(AiFinding.seq)))


@router.post("/analysis/{run_id}/findings/enrich", response_model=EnrichAccepted, status_code=202,
             summary="Generate (or regenerate) the AI findings of a run in the background")
def enrich_run(ar: RunDep, db: DB, actor: ActorDep):
    if ar.status != "succeeded":
        raise Conflict("Only a succeeded run can be enriched.", code="run_not_succeeded")
    if not get_settings().ai_enabled:
        raise Conflict("AI is disabled on this server (AI_ENABLED=false).", code="ai_disabled")
    if ar.ai_status == "running":
        raise Conflict("AI findings are already being generated for this run.", code="ai_running")
    from ...workers.tasks import dispatch_background
    from ...workers.tasks import enrich_run as task
    ar.ai_status, ar.ai_summary = "pending", {}
    rid = str(ar.id)
    on_commit(db, lambda: dispatch_background(task, rid))
    AuditRepository(db).record(actor, "enrich", "analysis", ar.id, ar.building_id, {"framework": ar.framework})
    return EnrichAccepted(run_id=ar.id, ai_status=ar.ai_status, status_url=f"/api/v1/analysis/{ar.id}/evidence")


@router.get("/buildings/{building_id}/requirement-sets", response_model=list[RequirementSetOut],
            summary="Imported requirement sets of a building")
def list_requirement_sets(b: BuildingDep, db: DB, project_id: uuid.UUID | None = None):
    q = select(RequirementSet).where(RequirementSet.building_id == b.id)
    if project_id:
        q = q.where(RequirementSet.project_id == project_id)
    return list(db.scalars(q.order_by(RequirementSet.framework, RequirementSet.version.desc())))


@router.post("/buildings/{building_id}/requirement-sets/{framework_slug}", response_model=RequirementSetDetail,
             status_code=201, summary="Import a requirement set from an uploaded workbook",
             description="Reads the requirement table of a stored workbook (e.g. a G36 requirements list) and makes it the "
                         "active set for the project. It replaces the embedded catalogue in the clause-level evidence of "
                         "later runs; scores and savings still use the embedded catalogue. Re-run the analysis to apply it.")
def import_requirement_set(framework_slug: str, body: RequirementImportIn, b: BuildingDep, db: DB, actor: ActorDep):
    fw = framework_of(framework_slug)
    doc = db.get(BuildingDocument, body.document_id)
    if doc is None or doc.building_id != b.id:
        raise NotFound("Document not found")
    project = project_service.resolve(db, b, body.project_id, actor)
    return requirements_service.import_set(db, b, project, doc, fw, actor, body.name, body.sheet)


@router.get("/buildings/{building_id}/requirement-sets/{set_id}/detail", response_model=RequirementSetDetail,
            summary="One requirement set with its items")
def requirement_set_detail(set_id: uuid.UUID, b: BuildingDep, db: DB):
    return requirements_service.get(db, b, set_id)


@router.post("/buildings/{building_id}/requirement-sets/{set_id}/activate", response_model=RequirementSetOut,
             summary="Make a requirement set the active one")
def activate_requirement_set(set_id: uuid.UUID, b: BuildingDep, db: DB, actor: ActorDep):
    return requirements_service.set_active(db, b, requirements_service.get(db, b, set_id), True, actor)


@router.post("/buildings/{building_id}/requirement-sets/{set_id}/deactivate", response_model=RequirementSetOut,
             summary="Return to the embedded catalogue")
def deactivate_requirement_set(set_id: uuid.UUID, b: BuildingDep, db: DB, actor: ActorDep):
    return requirements_service.set_active(db, b, requirements_service.get(db, b, set_id), False, actor)


@router.get("/buildings/{building_id}/findings/summary", summary="Findings summary of the latest runs of a project")
def findings_summary(b: BuildingDep, db: DB, actor: ActorDep, project_id: uuid.UUID | None = None):
    project = project_service.resolve(db, b, project_id, actor)
    out: dict[str, dict | None] = {}
    for fw in ("AIRAH", "G36"):
        ar = AnalysisRepository(db).latest(b.id, project.id, fw)
        if ar is None:
            out[fw] = None
            continue
        rows = db.scalars(select(AiFinding).where(AiFinding.run_id == ar.id)).all()
        sev: dict[str, int] = {}
        for f in rows:
            sev[f.rule_severity] = sev.get(f.rule_severity, 0) + 1
        E = ar.evidence or {}
        out[fw] = {"run_id": str(ar.id), "ai_status": ar.ai_status, "ai_summary": ar.ai_summary or {},
                   "findings": len(rows), "by_severity": sev, "strategy_summary": E.get("strategy_summary"),
                   "clause_summary": (E.get("clause_summary") or {}).get("by_status"),
                   "conflicts": len(E.get("conflicts") or []), "points": E.get("points"), "coverage": E.get("coverage")}
    return JSONResponse(out)
