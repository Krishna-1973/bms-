"""Report generation: AIRAH / ASHRAE G36 × Executive / Detailed gap, plus the optional combined overview (framework
BOTH), rendered from the latest succeeded analysis run(s) of a project, versioned, validated and stored as HTML and PDF
with checksums.

A report is refused (409) when the building data or project assumptions changed since that run. Every report is
validated before its files are stored (reports/validation.py); a failed critical check blocks approval."""
from __future__ import annotations

import hashlib
import logging
import re
import uuid
from datetime import UTC, datetime
from types import ModuleType

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..core.database import track_stored_object
from ..core.errors import Conflict, NotFound, Unavailable
from ..core.security import Actor
from ..engines import ENGINE_VERSION
from ..models import AnalysisRun, Building, GeneratedReport, Project, ReportEvidence
from ..repositories import (
    AnalysisRepository,
    AuditRepository,
    BuildingRepository,
    ExtractedDataRepository,
    MappingRepository,
    ProjectRepository,
    ReportRepository,
)
from ..schemas.common import FRAMEWORK_LABEL
from ..schemas.report import ReportOut, SnapshotOut
from ..services import analysis_service
from ..services.evidence import evidence_basis
from ..services.storage import get_storage, new_key
from . import context, detailed_gap_report, executive_report, narrative, overview_report, validation
from .render import PdfOut, ReportUnavailable, kpi_snapshot

log = logging.getLogger("bvd.reports")
KINDS: dict[str, ModuleType] = {"executive": executive_report, "detailed_gap": detailed_gap_report,
                                "overview": overview_report}
REPORT_LABEL = {**FRAMEWORK_LABEL, "BOTH": "AIRAH DA28 and ASHRAE G36"}
NARRATIVE_TASK = {"executive": ("executive_summary", "executive_writing"),
                  "detailed_gap": ("methodology_findings", "detailed_writing")}


def _check_current(db: Session, ar: AnalysisRun, b: Building, project: Project) -> AnalysisRun:
    if analysis_service.is_stale(db, ar, b, project):
        raise Conflict("Analysis is out of date: the building data or project assumptions changed since the last run. "
                       "Re-run the analysis, then generate the report.", details={"run_id": str(ar.id)},
                       code="analysis_stale")
    return ar


def latest_valid_run(db: Session, b: Building, project: Project, framework: str) -> AnalysisRun:
    ar = AnalysisRepository(db).latest(b.id, project.id, framework)
    if ar is None:
        raise Conflict(f"No {FRAMEWORK_LABEL[framework]} analysis for this project yet. Run the analysis first.",
                       code="analysis_missing")
    return _check_current(db, ar, b, project)


def pinned_run(db: Session, b: Building, project: Project, framework: str, run_id: uuid.UUID | None) -> AnalysisRun:
    """The run a report is rendered from: the requested one (it must be a succeeded, current run of this project and
    framework), or the latest valid run."""
    if run_id is None:
        return latest_valid_run(db, b, project, framework)
    ar = AnalysisRepository(db).get(b.id, run_id)
    if ar.project_id != project.id or ar.framework != framework:
        raise Conflict(f"Analysis run {run_id} belongs to another project or framework.", code="run_mismatch",
                       details={"run_id": str(run_id), "framework": ar.framework, "project_id": str(ar.project_id)})
    if ar.status != "succeeded":
        raise Conflict(f"Analysis run {run_id} has no results (status {ar.status}).", code="analysis_missing",
                       details={"run_id": str(run_id)})
    return _check_current(db, ar, b, project)


def calc_version(runs: list[AnalysisRun]) -> str:
    cats = sorted({str((r.inputs or {}).get("catalogue_version") or "")[:12] for r in runs} - {""})
    return f"engine {ENGINE_VERSION}" + (f" · catalogue {'+'.join(cats)}" if cats else "")


def create(db: Session, b: Building, project: Project, framework: str, kind: str, formats: list[str],
           actor: Actor, ai_summary: bool = True, run_id: uuid.UUID | None = None) -> GeneratedReport:
    if kind == "overview":
        framework = "BOTH"
        runs = [latest_valid_run(db, b, project, fw) for fw in ("AIRAH", "G36")]
        data_version = hashlib.sha256("|".join(r.input_fingerprint for r in runs).encode()).hexdigest()
    else:
        runs = [pinned_run(db, b, project, framework, run_id)]
        data_version = runs[0].input_fingerprint
    mod = KINDS[kind]
    repo = ReportRepository(db)
    version = repo.next_version(project.id, framework, kind)
    title = f"{REPORT_LABEL[framework]} · {mod.TITLE} · {b.name} · v{version}"
    narratives = {}
    if not ai_summary and kind in NARRATIVE_TASK:
        narratives = {NARRATIVE_TASK[kind][0]: narrative.Block(
            "not_generated", reason="Generated without the AI summary (quick download)").as_dict()}
    rep = repo.add(GeneratedReport(building_id=b.id, project_id=project.id, run_id=runs[0].id,
                                   run_ids=[str(r.id) for r in runs], framework=framework, kind=kind, version=version,
                                   status="queued", title=title[:300], formats=sorted(set(formats)), actor=actor.id,
                                   data_version=data_version, validation_status="pending", validation={},
                                   narratives=narratives, calc_version=calc_version(runs), kpis={}))
    AuditRepository(db).record(actor, "generate", "report", rep.id, b.id, {
        "framework": framework, "kind": kind, "version": version, "runs": rep.run_ids, "formats": rep.formats})
    return rep


def create_pair(db: Session, b: Building, project: Project, framework: str, formats: list[str], actor: Actor,
                ai_summary: bool = True, run_id: uuid.UUID | None = None) -> tuple[GeneratedReport, GeneratedReport]:
    """The executive report and detailed gap analysis of one analysis run (both pinned to the same snapshot)."""
    ar = pinned_run(db, b, project, framework, run_id)
    return (create(db, b, project, framework, "executive", formats, actor, ai_summary, ar.id),
            create(db, b, project, framework, "detailed_gap", formats, actor, ai_summary, ar.id))


def _stored_pdf(rep: GeneratedReport) -> bytes | None:
    """The stored PDF of a detailed gap analysis, for its document checks (the other kinds check the HTML only)."""
    if rep.kind != "detailed_gap" or not rep.pdf_key:
        return None
    try:
        return get_storage().get(rep.pdf_key)
    except Exception:  # noqa: BLE001 - a missing file is reported by the checks that need it
        log.warning("stored pdf unreadable", extra={"report": str(rep.id)})
        return None


def revalidate(db: Session, rep: GeneratedReport) -> GeneratedReport:
    if rep.status == "ready" and rep.html_key:
        res = validation.run(db, rep, get_storage().get(rep.html_key).decode("utf-8"), _stored_pdf(rep))
        rep.validation, rep.validation_status = res, res["status"]
        db.flush()
    return rep


def render_pair(db: Session, exec_id: uuid.UUID, gap_id: uuid.UUID) -> None:
    """Render both, then re-check the executive report now that its companion exists."""
    from ..core.events import emit
    render_stored(db, exec_id)
    render_stored(db, gap_id)
    rep = revalidate(db, ReportRepository(db).by_id(exec_id))
    db.commit()
    # Drop older versions of the same pair so Preview cannot reopen a stale v1 after an upgrade/re-run.
    for rid in (exec_id, gap_id):
        kept = ReportRepository(db).by_id(rid)
        if kept.status == "ready":
            prune_older_versions(db, kept)
    db.commit()
    emit("report.progress", {
        "report_id": str(rep.id), "kind": rep.kind, "status": rep.status,
        "stage": rep.status, "validation_status": rep.validation_status,
        "html_available": bool(rep.html_key), "pdf_available": bool(rep.pdf_key),
        "pdf_error": rep.pdf_error, "error": rep.error,
        "message": "Ready" if rep.status == "ready" else (rep.error or "Failed"),
    }, building_id=rep.building_id)


def delete_report(db: Session, rep: GeneratedReport, actor: Actor | None = None) -> None:
    """Remove a report row and its stored HTML/PDF files (evidence rows cascade)."""
    st = get_storage()
    for key in (rep.html_key, rep.pdf_key):
        if key:
            try:
                st.delete(key)
            except Exception:  # noqa: BLE001 - missing object must not block the DB delete
                log.warning("stored report file unreadable during delete", extra={"report": str(rep.id), "key": key})
    if actor is not None:
        AuditRepository(db).record(actor, "delete", "report", rep.id, rep.building_id, {
            "framework": rep.framework, "kind": rep.kind, "version": rep.version})
    db.execute(delete(ReportEvidence).where(ReportEvidence.report_id == rep.id))
    db.delete(rep)
    db.flush()


def prune_older_versions(db: Session, keep: GeneratedReport) -> int:
    """Delete every earlier version of the same project/framework/kind. Returns how many were removed."""
    older = list(db.scalars(
        select(GeneratedReport).where(
            GeneratedReport.project_id == keep.project_id,
            GeneratedReport.framework == keep.framework,
            GeneratedReport.kind == keep.kind,
            GeneratedReport.id != keep.id,
            GeneratedReport.version < keep.version,
        )).all())
    for rep in older:
        delete_report(db, rep)
    return len(older)


def _run_entry(ar: AnalysisRun, R: dict, ctx: dict) -> dict:
    return {"run_id": str(ar.id), "framework": ar.framework, "fingerprint": ar.input_fingerprint, "overall": R["overall"],
            "scores": R["scores"], "annual_savings": R.get("totC"), "quantified": ctx["quant"]["quantified"]}


def extras(db: Session, b: Building, project: Project, ar: AnalysisRun, rep: GeneratedReport | None, R: dict) -> dict:
    gaps = AnalysisRepository(db).gaps(ar.id)
    mappings = {m.tag: {"s": m.status, "method": m.method, "auto": m.auto}
                for m in MappingRepository(db).for_framework(b.id, ar.framework)}
    facts = [{"field": f.field, "confidence": f.confidence, "verification_status": f.verification_status, "page": f.page,
              "method": f.method} for f in ExtractedDataRepository(db).for_building(b.id)]
    x = {
        "is_demo": b.is_demo,
        "version": rep.version if rep else None,
        "report_id": str(rep.id) if rep else None,
        "run_id": str(ar.id),
        "fingerprint": ar.input_fingerprint,
        "project_name": project.name,
        "project_id": str(project.id),
        "generated_at": datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
        "gap_meta": [{"discipline": g.discipline, "verification": g.verification or ""} for g in gaps],
        "evidence": evidence_basis(ar.inputs or {}, R, mappings, facts),
        "framework_label": FRAMEWORK_LABEL[ar.framework],
        "ai_status": ar.ai_status, "ai_summary": ar.ai_summary or {},
        "narratives": (rep.narratives if rep else None) or {},
        "validation": (rep.validation if rep else None) or {},
    }
    if R:
        x.update(context.build(db, b, ar, R, list(gaps), x["evidence"]))
        x["data_block"] = validation.data_block({
            "report_id": x["report_id"], "kind": rep.kind if rep else "preview", "building_id": str(b.id),
            "building_name": b.name, "framework": ar.framework, "runs": [_run_entry(ar, R, x)],
            "documents": [{"id": d["id"], "name": d["name"], "sha256": d["sha256"]} for d in x["documents"]],
            "findings": [f["uuid"] for f in x["findings"]]})
    return x


def _overview_parts(db: Session, b: Building, project: Project, rep: GeneratedReport) -> tuple[list[dict], dict]:
    parts = []
    for rid in rep.run_ids or [str(rep.run_id)]:
        ar = AnalysisRepository(db).get(b.id, uuid.UUID(rid))
        R = analysis_service.results(ar)
        if R is None:
            raise NotFound("The analysis run has no results")
        parts.append({"R": R, "x": extras(db, b, project, ar, rep, R), "run": ar})
    first = parts[0]["x"]
    x = {**first, "parts": parts, "data_block": validation.data_block({
        "report_id": str(rep.id), "kind": "overview", "building_id": str(b.id), "building_name": b.name,
        "framework": "BOTH", "runs": [_run_entry(p["run"], p["R"], p["x"]) for p in parts],
        "documents": [{"id": d["id"], "name": d["name"], "sha256": d["sha256"]} for d in first["documents"]],
        "findings": []})}
    return parts, x


def _narratives(db: Session, b: Building, project: Project, ar: AnalysisRun, rep: GeneratedReport, x: dict) -> dict:
    if rep.kind not in NARRATIVE_TASK:
        return {}
    key, task = NARRATIVE_TASK[rep.kind]
    gaps = [f"[{g['severity']}] {g['ref']}: {g['title']} ({g['status']})" for g in x.get("gap_rows", [])[:12]]
    query = ("executive summary energy savings risks priority gaps" if rep.kind == "executive"
             else "control sequence points verification commissioning methodology")
    try:
        blk = narrative.draft(db, task=task, building_id=b.id, building_name=b.name, framework=ar.framework, run_id=ar.id,
                              values=x["narrative_values"], descriptions=x["narrative_desc"], gaps=gaps, query=query,
                              project_id=project.id)
    except Exception as e:  # noqa: BLE001 - the report renders without the block
        log.warning("narrative failed", extra={"report": str(rep.id), "error": str(e)[:200]})
        blk = narrative.Block("not_generated", reason=f"{type(e).__name__}: {e}"[:300])
    return {key: blk.as_dict()}


def _record_evidence(db: Session, rep: GeneratedReport, x: dict) -> None:
    db.execute(delete(ReportEvidence).where(ReportEvidence.report_id == rep.id))
    n = 0
    for d in x.get("documents") or []:
        n += 1
        db.add(ReportEvidence(report_id=rep.id, building_id=rep.building_id, ordinal=n, role="source_document",
                              document_id=uuid.UUID(d["id"]), document_name=d["name"][:300], document_sha256=d["sha256"],
                              label=d["kind_label"]))
    for f in x.get("findings") or []:
        for e in f["evidence"]:
            n += 1
            db.add(ReportEvidence(report_id=rep.id, building_id=rep.building_id, ordinal=n, role="finding_citation",
                                  document_id=uuid.UUID(e["document_id"]) if e["document_id"] else None,
                                  chunk_id=uuid.UUID(e["chunk_id"]) if e["chunk_id"] else None,
                                  document_name=(e["document"] or "")[:300], page=e["page"], sheet=e["sheet"],
                                  cell_range=e["cell_range"], label=f"{f['id']} · {f['ref']}"))


def render_stored(db: Session, report_id: uuid.UUID) -> GeneratedReport:
    """Render, validate and store the files of a queued report. Failures are recorded on the row."""
    from ..core.events import emit
    rep = ReportRepository(db).by_id(report_id)
    b = BuildingRepository(db).get(rep.building_id)
    project = ProjectRepository(db).get(b.id, rep.project_id)
    ar = AnalysisRepository(db).get(b.id, rep.run_id)
    rep.status, rep.error = "rendering", None
    # The narrative blocks call the local model for minutes; no write transaction may stay open meanwhile (SQLite
    # would refuse every other write until it ends).
    db.commit()
    emit("report.progress", {"report_id": str(rep.id), "kind": rep.kind, "status": "rendering",
                             "stage": "preparing", "message": "Preparing report data"}, building_id=b.id)
    mod = KINDS[rep.kind]
    try:
        if rep.kind == "overview":
            parts, x = _overview_parts(db, b, project, rep)
            R = parts[0]["R"]
        else:
            R = analysis_service.results(ar)
            if R is None:
                raise NotFound("The analysis run has no results")
            x = extras(db, b, project, ar, rep, R)
            if not rep.narratives:
                emit("report.progress", {"report_id": str(rep.id), "kind": rep.kind, "status": "rendering",
                                         "stage": "drafting_narrative", "message": "Drafting AI narrative"}, building_id=b.id)
                rep.narratives = _narratives(db, b, project, ar, rep, x)
                x["narratives"] = rep.narratives
            rep.kpis = kpi_snapshot(R, x)
        emit("report.progress", {"report_id": str(rep.id), "kind": rep.kind, "status": "rendering",
                                 "stage": "rendering_html", "message": "Building HTML report"}, building_id=b.id)
        html = mod.html(R, x)
        rep.validation = validation.run(db, rep, html)
        rep.validation_status = rep.validation["status"]
        _record_evidence(db, rep, x)
        st = get_storage()
        if "html" in rep.formats or not rep.formats:
            data = html.encode("utf-8")
            key = new_key("reports", b.id, ".html")
            st.put(key, data, "text/html; charset=utf-8")
            track_stored_object(db, key)
            rep.html_key, rep.html_sha256, rep.html_size = key, hashlib.sha256(data).hexdigest(), len(data)
        if "pdf" in rep.formats:
            emit("report.progress", {"report_id": str(rep.id), "kind": rep.kind, "status": "rendering",
                                     "stage": "rendering_pdf", "message": "Printing A4 PDF"}, building_id=b.id)
            try:
                out = mod.pdf(R, x)
            except ReportUnavailable as e:
                log.warning("pdf unavailable", extra={"report": str(rep.id), "error": str(e)[:200]})
                rep.pdf_error = "PDF rendering is unavailable on this server (it needs Chromium via Playwright, or " \
                                "WeasyPrint with its system libraries). Download the HTML and print it, or run the " \
                                "Docker image."
            else:
                key = new_key("reports", b.id, ".pdf")
                st.put(key, out.data, "application/pdf")
                track_stored_object(db, key)
                rep.pdf_key, rep.pdf_sha256, rep.pdf_size = key, hashlib.sha256(out.data).hexdigest(), len(out.data)
                rep.pdf_engine, rep.page_count = out.engine, out.pages
                if rep.kind == "detailed_gap":
                    emit("report.progress", {"report_id": str(rep.id), "kind": rep.kind, "status": "rendering",
                                             "stage": "validating", "message": "Validating PDF & figures"}, building_id=b.id)
                    rep.validation = validation.run(db, rep, html, out.data)
                    rep.validation_status = rep.validation["status"]
        if rep.kind == "detailed_gap":
            rep.template_version = detailed_gap_report.TEMPLATE_VERSION
        rep.status = "ready" if (rep.html_key or rep.pdf_key) else "failed"
        if rep.status == "failed":
            rep.error = rep.pdf_error or "Nothing was rendered"
    except Exception as e:  # noqa: BLE001 - recorded on the report
        log.exception("report failed", extra={"report": str(rep.id)})
        rep.status, rep.error = "failed", f"{type(e).__name__}: {e}"[:2000]
    db.commit()
    emit("report.progress", {
        "report_id": str(rep.id), "kind": rep.kind, "status": rep.status,
        "stage": rep.status, "validation_status": rep.validation_status,
        "html_available": bool(rep.html_key), "pdf_available": bool(rep.pdf_key),
        "pdf_error": rep.pdf_error, "error": rep.error,
        "message": "Ready" if rep.status == "ready" else (rep.error or "Failed"),
    }, building_id=b.id)
    return rep


def _context(db: Session, rep: GeneratedReport) -> tuple[dict, dict]:
    b = BuildingRepository(db).get(rep.building_id)
    project = ProjectRepository(db).get(b.id, rep.project_id)
    if rep.kind == "overview":
        parts, x = _overview_parts(db, b, project, rep)
        return parts[0]["R"], x
    ar = AnalysisRepository(db).get(b.id, rep.run_id)
    R = analysis_service.results(ar)
    if R is None:
        raise NotFound("The analysis run has no results")
    return R, extras(db, b, project, ar, rep, R)


def fragment(db: Session, rep: GeneratedReport, asset_base: str = "/assets") -> str:
    R, x = _context(db, rep)
    return KINDS[rep.kind].fragment(R, x, asset_base)


def preview_pdf(db: Session, b: Building, project: Project, framework: str, kind: str,
                run_id: uuid.UUID | None = None) -> PdfOut:
    """The PDF a report version would have, rendered from a run without storing anything (no AI summary)."""
    ar = pinned_run(db, b, project, framework, run_id)
    R = analysis_service.results(ar)
    if R is None:
        raise NotFound("The analysis run has no results")
    x = extras(db, b, project, ar, None, R)
    if kind in NARRATIVE_TASK:
        x["narratives"] = {NARRATIVE_TASK[kind][0]: narrative.Block(
            "not_generated", reason="Preview: the AI summary is drafted when a report version is generated").as_dict()}
    try:
        return KINDS[kind].pdf(R, x)
    except ReportUnavailable as e:
        raise Unavailable("PDF rendering is unavailable on this server (it needs Chromium via Playwright, or "
                          "WeasyPrint with its system libraries).", details={"reason": str(e)[:400]},
                          code="pdf_unavailable") from e


def _passing_validation(db: Session, rep: GeneratedReport, action: str) -> dict:
    """Re-run validation on the stored HTML (a companion report may have changed); a failed critical check refuses the
    action (409 validation_failed)."""
    if rep.status != "ready":
        raise Conflict(f"Only a ready report can be {action}.", code="report_not_ready")
    if rep.html_key:
        html = get_storage().get(rep.html_key).decode("utf-8")
    else:
        R, x = _context(db, rep)
        html = KINDS[rep.kind].html(R, x)
    res = validation.run(db, rep, html, _stored_pdf(rep))
    if res["status"] == "failed":
        failed = [c for c in res["checks"] if not c["ok"]]
        raise Conflict(f"The report failed validation and cannot be {action}: " +
                       "; ".join(f"{c['label']} ({c['detail']})" if c["detail"] else c["label"] for c in failed[:4]),
                       details={"failed": [c["id"] for c in failed], "checks": failed}, code="validation_failed")
    rep.validation, rep.validation_status = res, res["status"]
    return res


def review(db: Session, rep: GeneratedReport, actor: Actor) -> GeneratedReport:
    """Record that a person reviewed the report (the step before approval). Refused when validation fails."""
    res = _passing_validation(db, rep, "reviewed")
    if rep.reviewed_at is None:
        rep.reviewed_by, rep.reviewed_at = actor.id, datetime.now(UTC)
        AuditRepository(db).record(actor, "review", "report", rep.id, rep.building_id, {
            "kind": rep.kind, "framework": rep.framework, "version": rep.version, "validation": res["status"]})
    db.flush()
    return rep


def approve(db: Session, rep: GeneratedReport, actor: Actor) -> GeneratedReport:
    """Approve a ready report. Validation is re-run on the stored HTML first (a companion report may have changed);
    a failed critical check refuses the approval (409 validation_failed)."""
    res = _passing_validation(db, rep, "approved")
    if rep.approved_at is None:
        rep.approved_by, rep.approved_at = actor.id, datetime.now(UTC)
        AuditRepository(db).record(actor, "approve", "report", rep.id, rep.building_id, {
            "kind": rep.kind, "framework": rep.framework, "version": rep.version, "validation": res["status"]})
    db.flush()
    return rep


def evidence_rows(db: Session, rep: GeneratedReport) -> list[ReportEvidence]:
    return list(db.scalars(select(ReportEvidence).where(ReportEvidence.report_id == rep.id,
                                                        ReportEvidence.building_id == rep.building_id)
                           .order_by(ReportEvidence.ordinal)).all())


def download(db: Session, rep: GeneratedReport, fmt: str) -> tuple[bytes, str, str]:
    key = rep.pdf_key if fmt == "pdf" else rep.html_key
    if not key:
        raise NotFound(rep.pdf_error if fmt == "pdf" and rep.pdf_error else f"No {fmt.upper()} file for this report")
    data = get_storage().get(key)
    b = BuildingRepository(db).get(rep.building_id)
    name = re.sub(r'[\\/:*?"<>|\r\n]+', "-", f"{KINDS[rep.kind].TITLE} - {b.name} - "
                                               f"{REPORT_LABEL[rep.framework]} - v{rep.version}")[:150]
    ctype = "application/pdf" if fmt == "pdf" else "text/html; charset=utf-8"
    return data, ctype, f"{name}.{fmt}"


def lifecycle(rep: GeneratedReport) -> str:
    """generating → generated → validated (passed or warnings) → reviewed → approved; failed at any step."""
    if rep.status == "failed":
        return "failed"
    if rep.status != "ready":
        return "generating"
    if rep.approved_at:
        return "approved"
    if rep.reviewed_at:
        return "reviewed"
    return "validated" if rep.validation_status in ("passed", "warnings") else "generated"


def report_out(rep: GeneratedReport) -> ReportOut:
    return ReportOut(id=rep.id, building_id=rep.building_id, project_id=rep.project_id, run_id=rep.run_id,
                     run_ids=[uuid.UUID(r) for r in (rep.run_ids or [str(rep.run_id)])],
                     framework=rep.framework, kind=rep.kind, version=rep.version, status=rep.status, title=rep.title,
                     html_available=bool(rep.html_key), pdf_available=bool(rep.pdf_key), html_sha256=rep.html_sha256,
                     pdf_sha256=rep.pdf_sha256, html_size=rep.html_size, pdf_size=rep.pdf_size, pdf_error=rep.pdf_error,
                     error=rep.error, created_at=rep.created_at, data_version=rep.data_version,
                     validation_status=rep.validation_status, validation=rep.validation or {},
                     approved_by=rep.approved_by, approved_at=rep.approved_at, reviewed_by=rep.reviewed_by,
                     reviewed_at=rep.reviewed_at, calc_version=rep.calc_version, kpis=rep.kpis or {},
                     page_count=rep.page_count, pdf_engine=rep.pdf_engine, template_version=rep.template_version,
                     lifecycle=lifecycle(rep))


def snapshot(db: Session, ar: AnalysisRun) -> SnapshotOut:
    """The immutable snapshot a run represents, with the reports rendered from it."""
    b = BuildingRepository(db).get(ar.building_id)
    project = ProjectRepository(db).get(b.id, ar.project_id)
    res = ar.result
    reps = db.scalars(select(GeneratedReport).where(GeneratedReport.building_id == b.id, GeneratedReport.run_id == ar.id)
                      .order_by(GeneratedReport.created_at.desc())).all()
    return SnapshotOut(run_id=ar.id, building_id=b.id, project_id=project.id, framework=ar.framework, status=ar.status,
                       created_at=ar.created_at, finished_at=ar.finished_at, input_fingerprint=ar.input_fingerprint,
                       catalogue_version=(ar.inputs or {}).get("catalogue_version"), calc_version=calc_version([ar]),
                       stale=analysis_service.is_stale(db, ar, b, project), overall=res.overall if res else None,
                       scores=res.scores if res else {}, annual_savings=res.annual_savings if res else None,
                       annual_kwh_savings=res.annual_kwh_savings if res else None,
                       gap_count=res.gap_count if res else None, inputs=ar.inputs or {},
                       reports=[report_out(r) for r in reps])


__all__ = ["approve", "create", "create_pair", "download", "evidence_rows", "fragment", "latest_valid_run", "lifecycle",
           "pinned_run", "preview_pdf", "render_pair", "render_stored", "report_out", "review", "revalidate", "snapshot"]
