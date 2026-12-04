from __future__ import annotations

import uuid
from typing import Any, Literal

from fastapi import APIRouter, Query
from fastapi.responses import HTMLResponse, JSONResponse, Response

from ...core.database import on_commit
from ...core.security import require_building_access
from ...models import GeneratedReport
from ...reports import report_service
from ...repositories import AnalysisRepository, ProjectRepository, ReportRepository
from ...schemas.common import framework
from ...schemas.report import (
    OverviewRequest,
    ReportEvidenceOut,
    ReportOut,
    ReportPairOut,
    ReportRequest,
    SnapshotOut,
)
from ...services import analysis_service, project_service
from ...services.document_service import content_disposition
from .deps import DB, ActorDep, BuildingDep

router = APIRouter(tags=["reports"])

AsyncQuery = Query(False, alias="async", description="Render on the worker and return 202 with a status URL")
STALE: dict[int | str, dict[str, Any]] = {
    409: {"description": "No analysis yet, or the analysis is out of date (error.code analysis_missing / analysis_stale)"}}


def _generate(db: DB, b, body: ReportRequest | OverviewRequest, kind: str, actor, async_: bool):
    project = project_service.resolve(db, b, body.project_id, actor)
    fw = "BOTH" if isinstance(body, OverviewRequest) else framework(body.framework)
    rep = report_service.create(db, b, project, fw, kind, list(body.formats), actor,
                                ai_summary=getattr(body, "ai_summary", True), run_id=getattr(body, "run_id", None))
    if async_:
        from ...workers.tasks import dispatch_background, generate_report
        rid = str(rep.id)
        on_commit(db, lambda: dispatch_background(generate_report, rid))
        return JSONResponse(status_code=202, content=report_service.report_out(rep).model_dump(mode="json"),
                            headers={"Location": f"/api/v1/reports/{rep.id}"})
    report_service.render_stored(db, rep.id)
    return JSONResponse(status_code=201, content=report_service.report_out(rep).model_dump(mode="json"),
                        headers={"Location": f"/api/v1/reports/{rep.id}"})


@router.post("/buildings/{building_id}/reports/executive", response_model=ReportOut, status_code=201,
             responses={202: {"model": ReportOut}, **STALE}, summary="Generate an Executive report (AIRAH or ASHRAE G36)",
             description="Renders from the project's latest succeeded run of the framework. Each call creates a new "
                         "version; files are kept. PDF failures are reported in pdf_error, the HTML is still produced.")
def executive(body: ReportRequest, b: BuildingDep, db: DB, actor: ActorDep, async_: bool = AsyncQuery):
    return _generate(db, b, body, "executive", actor, async_)


@router.post("/buildings/{building_id}/reports/detailed-gap-analysis", response_model=ReportOut, status_code=201,
             responses={202: {"model": ReportOut}, **STALE},
             summary="Generate a Detailed gap analysis (AIRAH or ASHRAE G36)")
def detailed_gap(body: ReportRequest, b: BuildingDep, db: DB, actor: ActorDep, async_: bool = AsyncQuery):
    return _generate(db, b, body, "detailed_gap", actor, async_)


@router.post("/buildings/{building_id}/reports/pair", response_model=ReportPairOut, status_code=201,
             responses={202: {"model": ReportPairOut}, **STALE},
             summary="Generate the Executive report and the Detailed gap analysis from one analysis run",
             description="Both reports are pinned to the same run (run_id, or the latest valid run), so their figures "
                         "come from one snapshot; the validation checks same_snapshot and kpi_consistency confirm it.")
def pair(body: ReportRequest, b: BuildingDep, db: DB, actor: ActorDep, async_: bool = AsyncQuery):
    project = project_service.resolve(db, b, body.project_id, actor)
    ex, gap = report_service.create_pair(db, b, project, framework(body.framework), list(body.formats), actor,
                                         ai_summary=body.ai_summary, run_id=body.run_id)

    def out() -> dict:
        return ReportPairOut(run_id=ex.run_id, executive=report_service.report_out(ex),
                             detailed_gap=report_service.report_out(gap)).model_dump(mode="json")
    if async_:
        from ...workers.tasks import dispatch_background, generate_report_pair
        ids = (str(ex.id), str(gap.id))
        on_commit(db, lambda: dispatch_background(generate_report_pair, *ids))
        return JSONResponse(status_code=202, content=out())
    report_service.render_pair(db, ex.id, gap.id)
    db.refresh(ex)
    return JSONResponse(status_code=201, content=out())


@router.post("/buildings/{building_id}/reports/overview", response_model=ReportOut, status_code=201,
             responses={202: {"model": ReportOut}, **STALE},
             summary="Generate the combined management overview (AIRAH and ASHRAE G36 side by side)",
             description="Needs a current analysis of both frameworks. The two assessments are shown separately; their "
                         "scores and savings are never combined.")
def overview(body: OverviewRequest, b: BuildingDep, db: DB, actor: ActorDep, async_: bool = AsyncQuery):
    return _generate(db, b, body, "overview", actor, async_)


@router.get("/buildings/{building_id}/reports", response_model=list[ReportOut], summary="Report history")
def history(b: BuildingDep, db: DB, project_id: uuid.UUID | None = None,
            latest_only: bool = Query(False, description="When true, return only the newest ready version of each kind")):
    if project_id:
        ProjectRepository(db).get(b.id, project_id)
    rows = list(ReportRepository(db).for_project(b.id, project_id))
    if latest_only:
        best: dict[tuple[str, str], GeneratedReport] = {}
        for r in rows:
            if r.status != "ready":
                continue
            key = (r.framework, r.kind)
            cur = best.get(key)
            if cur is None or (r.version, str(r.created_at)) > (cur.version, str(cur.created_at)):
                best[key] = r
        rows = sorted(best.values(), key=lambda r: (r.created_at, r.version), reverse=True)
    return [report_service.report_out(r) for r in rows]


@router.get("/buildings/{building_id}/reports/preview", response_class=HTMLResponse, responses=STALE,
            summary="In-app report view of the latest valid run (HTML fragment, nothing stored)")
def preview(b: BuildingDep, db: DB, actor: ActorDep, framework_slug: str = Query(..., alias="framework"),
            kind: Literal["executive", "detailed_gap"] = "executive", project_id: uuid.UUID | None = None,
            run_id: uuid.UUID | None = None, asset_base: str = Query("/assets", pattern=r"^/[A-Za-z0-9/_-]*$")):
    project = project_service.resolve(db, b, project_id, actor)
    ar = report_service.pinned_run(db, b, project, framework(framework_slug), run_id)
    R = analysis_service.results(ar)
    x = report_service.extras(db, b, project, ar, None, R or {})
    return HTMLResponse(report_service.KINDS[kind].fragment(R, x, asset_base))


@router.get("/buildings/{building_id}/reports/preview.pdf", response_class=Response,
            responses={200: {"content": {"application/pdf": {}}}, 503: {"description": "No PDF engine (pdf_unavailable)"},
                       **STALE},
            summary="A4 PDF preview of a report from one analysis run (rendered, nothing stored)",
            description="Same layout as a generated version, without the AI summary. Defaults to the latest valid run.")
def preview_pdf(b: BuildingDep, db: DB, actor: ActorDep, framework_slug: str = Query(..., alias="framework"),
                kind: Literal["executive", "detailed_gap"] = "executive", project_id: uuid.UUID | None = None,
                run_id: uuid.UUID | None = None):
    project = project_service.resolve(db, b, project_id, actor)
    out = report_service.preview_pdf(db, b, project, framework(framework_slug), kind, run_id)
    name = f"{kind}-preview.pdf"
    return Response(out.data, media_type="application/pdf", headers={
        "Content-Disposition": content_disposition(name, inline=True), "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-store", "X-Pdf-Engine": out.engine, "X-Page-Count": str(out.pages)})


def _scoped(db: DB, b, report_id: uuid.UUID) -> GeneratedReport:
    return ReportRepository(db).get(b.id, report_id)


def _by_id(db: DB, actor, report_id: uuid.UUID) -> GeneratedReport:
    rep = ReportRepository(db).by_id(report_id)
    require_building_access(actor, rep.building_id)
    return rep


def _file(db: DB, rep: GeneratedReport, fmt: str) -> Response:
    data, ctype, name = report_service.download(db, rep, fmt)
    return Response(data, media_type=ctype, headers={
        "Content-Disposition": content_disposition(name), "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-store", "ETag": f'"{rep.pdf_sha256 if fmt == "pdf" else rep.html_sha256}"'})


FormatQuery = Query("html", alias="format", pattern="^(html|pdf)$")


@router.get("/buildings/{building_id}/reports/{report_id}", response_model=ReportOut, summary="One report")
def get_scoped(report_id: uuid.UUID, b: BuildingDep, db: DB):
    return report_service.report_out(_scoped(db, b, report_id))


@router.get("/buildings/{building_id}/reports/{report_id}/download", summary="Download a report file")
def download_scoped(report_id: uuid.UUID, b: BuildingDep, db: DB, fmt: str = FormatQuery):
    return _file(db, _scoped(db, b, report_id), fmt)


@router.get("/reports/{report_id}", response_model=ReportOut, summary="One report (by report id)")
def get_report(report_id: uuid.UUID, db: DB, actor: ActorDep):
    return report_service.report_out(_by_id(db, actor, report_id))


@router.delete("/reports/{report_id}", status_code=204, summary="Delete a report version and its stored files")
def delete_report(report_id: uuid.UUID, db: DB, actor: ActorDep):
    report_service.delete_report(db, _by_id(db, actor, report_id), actor)
    db.commit()
    return Response(status_code=204)


@router.get("/reports/{report_id}/download", summary="Download a report file (by report id)")
def download(report_id: uuid.UUID, db: DB, actor: ActorDep, fmt: str = FormatQuery):
    return _file(db, _by_id(db, actor, report_id), fmt)


@router.get("/reports/{report_id}/fragment", response_class=HTMLResponse,
            summary="The report as an HTML fragment for the in-app view")
def fragment(report_id: uuid.UUID, db: DB, actor: ActorDep,
             asset_base: str = Query("/assets", pattern=r"^/[A-Za-z0-9/_-]*$")):
    return HTMLResponse(report_service.fragment(db, _by_id(db, actor, report_id), asset_base))


@router.post("/reports/{report_id}/approve", response_model=ReportOut,
             responses={409: {"description": "Not ready, or a critical validation check failed (validation_failed)"}},
             summary="Approve a report (refused when a critical validation check fails)")
def approve(report_id: uuid.UUID, db: DB, actor: ActorDep):
    return report_service.report_out(report_service.approve(db, _by_id(db, actor, report_id), actor))


@router.post("/reports/{report_id}/review", response_model=ReportOut,
             responses={409: {"description": "Not ready, or a critical validation check failed (validation_failed)"}},
             summary="Mark a report as reviewed (the step before approval; refused when validation fails)")
def review(report_id: uuid.UUID, db: DB, actor: ActorDep):
    return report_service.report_out(report_service.review(db, _by_id(db, actor, report_id), actor))


@router.post("/reports/{report_id}/validate", response_model=ReportOut, summary="Re-run the report validation checks")
def revalidate(report_id: uuid.UUID, db: DB, actor: ActorDep):
    return report_service.report_out(report_service.revalidate(db, _by_id(db, actor, report_id)))


@router.get("/analysis/{run_id}/snapshot", response_model=SnapshotOut,
            summary="The immutable snapshot of a run: inputs, fingerprint, versions, headline results, bound reports")
def run_snapshot(run_id: uuid.UUID, db: DB, actor: ActorDep):
    ar = AnalysisRepository(db).by_id(run_id)
    require_building_access(actor, ar.building_id)
    return report_service.snapshot(db, ar)


@router.get("/reports/{report_id}/evidence", response_model=list[ReportEvidenceOut],
            summary="Source documents and cited excerpts the report relies on")
def report_evidence(report_id: uuid.UUID, db: DB, actor: ActorDep):
    return report_service.evidence_rows(db, _by_id(db, actor, report_id))
