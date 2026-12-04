from __future__ import annotations

import uuid

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

from ...core.database import on_commit
from ...core.security import require_building_access
from ...repositories import AnalysisRepository, BuildingRepository, ProjectRepository
from ...schemas.analysis import CompleteOut, RunAccepted, RunOut, RunRequest, RunSummary
from ...schemas.common import framework
from ...services import analysis_service, engine_inputs, project_service
from .deps import DB, ActorDep, BuildingDep

router = APIRouter(tags=["analysis"])

AsyncQuery = Query(False, alias="async", description="Queue the run on the worker and return 202 with a status URL")


def _start(db: DB, b, body: RunRequest, fw: str, actor, async_: bool):
    project = project_service.resolve(db, b, body.project_id, actor)
    if async_:
        from ...workers.tasks import dispatch, run_analysis
        ar = analysis_service.queue(db, b, project, fw, actor, body.tz_offset_minutes)
        on_commit(db, lambda: dispatch(run_analysis, str(ar.id), actor.id))
        return ar, project, True
    return analysis_service.run(db, b, project, fw, actor, body.tz_offset_minutes), project, False


def _respond(db: DB, b, ar, project, queued: bool):
    if queued:
        return JSONResponse(status_code=202, content=RunAccepted(
            run_id=ar.id, status=ar.status, status_url=f"/api/v1/buildings/{b.id}/analysis/{ar.id}").model_dump(mode="json"))
    return analysis_service.run_out(db, ar, b, project)


@router.post("/buildings/{building_id}/analysis/airah", response_model=RunOut,
             responses={202: {"model": RunAccepted}}, summary="Run the AIRAH DA28 analysis",
             description="Runs on the building's current data and the project's assumptions. status is 'succeeded' or "
                         "'failed'; only a succeeded run has results.")
def run_airah(b: BuildingDep, db: DB, actor: ActorDep, body: RunRequest | None = None, async_: bool = AsyncQuery):
    b.basis = "AIRAH"
    return _respond(db, b, *_start(db, b, body or RunRequest(), "AIRAH", actor, async_))


@router.post("/buildings/{building_id}/analysis/ashrae-g36", response_model=RunOut,
             responses={202: {"model": RunAccepted}}, summary="Run the ASHRAE Guideline 36 analysis")
def run_g36(b: BuildingDep, db: DB, actor: ActorDep, body: RunRequest | None = None, async_: bool = AsyncQuery):
    b.basis = "G36"
    return _respond(db, b, *_start(db, b, body or RunRequest(), "G36", actor, async_))


@router.post("/buildings/{building_id}/analysis/complete", response_model=CompleteOut,
             responses={202: {"model": list[RunAccepted]}}, summary="Run AIRAH and ASHRAE G36 (two separate runs)")
def run_complete(b: BuildingDep, db: DB, actor: ActorDep, body: RunRequest | None = None, async_: bool = AsyncQuery):
    body = body or RunRequest()
    started = [_start(db, b, body, fw, actor, async_) for fw in ("AIRAH", "G36")]
    if async_:
        return JSONResponse(status_code=202, content=[RunAccepted(
            run_id=ar.id, status=ar.status, status_url=f"/api/v1/buildings/{b.id}/analysis/{ar.id}").model_dump(mode="json")
            for ar, _, _ in started])
    return CompleteOut(runs=[analysis_service.run_out(db, ar, b, p) for ar, p, _ in started])


@router.get("/buildings/{building_id}/analysis", response_model=list[RunSummary], summary="Run history")
def list_runs(b: BuildingDep, db: DB, project_id: uuid.UUID | None = None,
              framework_slug: str | None = Query(None, alias="framework"), limit: int = Query(50, ge=1, le=200)):
    fw = framework(framework_slug) if framework_slug else None
    if project_id:
        ProjectRepository(db).get(b.id, project_id)
    runs = AnalysisRepository(db).history(b.id, project_id, fw, limit)
    return [analysis_service.run_out(db, ar, with_results=False) for ar in runs]


@router.get("/buildings/{building_id}/analysis/runs", response_model=list[RunSummary],
            summary="Runs of one project and framework a report can be rendered from",
            description="Newest first. stale is true when the building data or assumptions changed since the run; only "
                        "succeeded, current runs can be reported on.")
def list_report_runs(b: BuildingDep, db: DB, actor: ActorDep, framework_slug: str = Query(..., alias="framework"),
                     project_id: uuid.UUID | None = None, limit: int = Query(20, ge=1, le=200)):
    project = project_service.resolve(db, b, project_id, actor)
    fw = framework(framework_slug)
    current = engine_inputs.current_fingerprint(db, b, project, fw)
    out = []
    for ar in AnalysisRepository(db).history(b.id, project.id, fw, limit):
        r = analysis_service.run_out(db, ar, with_results=False)
        out.append(r.model_copy(update={"stale": ar.input_fingerprint != current} if ar.status == "succeeded" else {}))
    return out


@router.get("/buildings/{building_id}/analysis/latest", response_model=RunOut | None,
            summary="Latest succeeded run of a framework, with a stale flag")
def latest_run(b: BuildingDep, db: DB, actor: ActorDep, framework_slug: str = Query(..., alias="framework"),
               project_id: uuid.UUID | None = None):
    project = project_service.resolve(db, b, project_id, actor)
    ar = AnalysisRepository(db).latest(b.id, project.id, framework(framework_slug))
    return analysis_service.run_out(db, ar, b, project) if ar else None


@router.get("/buildings/{building_id}/analysis/{run_id}", response_model=RunOut, summary="One run with results")
def get_run(run_id: uuid.UUID, b: BuildingDep, db: DB):
    ar = AnalysisRepository(db).get(b.id, run_id)
    return analysis_service.run_out(db, ar, b, ProjectRepository(db).get(b.id, ar.project_id))


@router.get("/analysis/{run_id}", response_model=RunOut, summary="One run with results (by run id)")
def get_run_by_id(run_id: uuid.UUID, db: DB, actor: ActorDep):
    ar = AnalysisRepository(db).by_id(run_id)
    require_building_access(actor, ar.building_id)
    b = BuildingRepository(db).get(ar.building_id)
    return analysis_service.run_out(db, ar, b, ProjectRepository(db).get(b.id, ar.project_id))
