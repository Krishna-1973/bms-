"""Run the engines for one framework of one project and keep the run, its full result, and the gaps and savings
opportunities normalised for querying."""
from __future__ import annotations

import copy
import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..core.database import on_commit
from ..core.security import Actor
from ..engines.jsutil import Fmt, decode_nonfinite, encode_nonfinite, isfin, nonfinite_to_none
from ..engines.pipeline import run as run_engines
from ..models import AnalysisResult, AnalysisRun, Building, IdentifiedGap, Project, SavingsOpportunity
from ..models.base import utcnow
from ..repositories import AnalysisRepository, AuditRepository
from ..schemas.analysis import RunOut
from . import engine_inputs, points_service, run_evidence
from .evidence import gap_meta

log = logging.getLogger("bvd.analysis")


def local_now(tz_offset_minutes: int | None) -> datetime:
    if tz_offset_minutes is None:
        return datetime.now()
    return (datetime.now(UTC) - timedelta(minutes=tz_offset_minutes)).replace(tzinfo=None)


def run_meta(R: dict) -> str:
    F = Fmt(R.get("currency") or "£|en-GB")
    meta = f"Analysed {F.time_hm(R['ts'])} · {len(R['gaps'])} gaps · {F.short(R['totC'])}/yr identified"
    if R.get("billSrc") == "manual":
        meta += " · energy from manual"
    if R.get("err"):
        meta += " · Bills: " + R["err"]
    return meta


def _f(v: object) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and isfin(v) else None


def queue(db: Session, b: Building, project: Project, framework: str, actor: Actor,
          tz_offset_minutes: int | None = None) -> AnalysisRun:
    """Create the run row with the input snapshot (status queued)."""
    points_service.active_matrix(db, b, framework)
    inp = engine_inputs.build_input(db, b, project, framework, local_now(tz_offset_minutes))
    ar = AnalysisRepository(db).add(AnalysisRun(building_id=b.id, project_id=project.id, framework=framework, status="queued",
                                                input_fingerprint=engine_inputs.fingerprint(inp),
                                                inputs=engine_inputs.snapshot(inp), actor=actor.id))
    return ar


def execute(db: Session, ar: AnalysisRun, actor: Actor) -> AnalysisRun:
    """Run the engines on the building's current data. The engine's auto N/A is written back to the mappings."""
    from ..repositories import BuildingRepository, ProjectRepository
    b = BuildingRepository(db).get(ar.building_id)
    project = ProjectRepository(db).get(b.id, ar.project_id)
    ts = datetime.fromisoformat(ar.inputs["ts"]) if isinstance((ar.inputs or {}).get("ts"), str) else datetime.now()
    inp = engine_inputs.build_input(db, b, project, ar.framework, ts)
    ar.status, ar.started_at, ar.error = "running", utcnow(), None
    ar.inputs = engine_inputs.snapshot(inp)
    db.flush()
    work = copy.deepcopy(inp)
    try:
        R = run_engines(work)
    except Exception as e:  # noqa: BLE001 - a failed run is recorded, not raised
        log.exception("analysis failed", extra={"run": str(ar.id)})
        ar.status, ar.error, ar.finished_at = "failed", f"{type(e).__name__}: {e}"[:2000], utcnow()
        ar.input_fingerprint = engine_inputs.fingerprint(inp)
        db.flush()
        return ar
    engine_inputs.save_statuses(db, b.id, ar.framework, work["st"], actor=actor.id)
    ar.input_fingerprint = engine_inputs.fingerprint({**inp, "st": work["st"]})
    meta = run_meta(R)
    db.add(AnalysisResult(run_id=ar.id, building_id=b.id, overall=int(R["overall"]), scores=encode_nonfinite(R["scores"]),
                          annual_savings=_f(R.get("totC")), annual_kwh_savings=_f(R.get("totK")),
                          gap_count=len(R["gaps"]), meta=meta, results=encode_nonfinite(R)))
    evidence = run_evidence.compute(db, b, ar.project_id, ar.framework, R, inp["wb"], work["st"], inp.get("cst"),
                                    inp["texts"].get("manual") or "")
    ar.evidence = encode_nonfinite(evidence)
    cats = evidence["gap_categories"]
    gm = gap_meta(R, inp["wb"])
    for i, g in enumerate(R["gaps"]):
        db.add(IdentifiedGap(run_id=ar.id, building_id=b.id, seq=i + 1, layer=str(g.get("layer") or ""),
                             strategy_n=g.get("strat"), title=str(g.get("title") or ""), standard=g.get("standard"),
                             observed=g.get("observed"), evidence=list(g.get("evidence") or []), action=g.get("action"),
                             priority=str(g.get("priority") or ""), discipline=gm[i]["discipline"],
                             verification=gm[i]["verification"], annual_value=_f(g.get("cost")), kwh=_f(g.get("kwh")),
                             unlock_value=_f(g.get("unlock")), category=cats[i]["category"],
                             category_rule=cats[i]["rule"], evidence_status=cats[i]["evidence_status"]))
    for s in R.get("strat", []):
        db.add(SavingsOpportunity(run_id=ar.id, building_id=b.id, strategy_n=s["n"],
                                  name=_strategy_name(inp["wb"], s["n"]),
                                  status=s["status"], phase=s.get("phase") or _strategy_phase(inp["wb"], s["n"]),
                                  readiness=_f(s.get("rd")) or 0.0, kwh=_f(s.get("kwh")) or 0.0,
                                  gas_kwh=_f(s.get("gkwh")) or 0.0, water_kl=_f(s.get("wkl")) or 0.0,
                                  annual_value=_f(s.get("cost")) or 0.0, missing_points=list(s.get("miss") or [])))
    ar.status, ar.finished_at = "succeeded", utcnow()
    db.flush()
    schedule_enrichment(db, ar)
    AuditRepository(db).record(actor, "run", "analysis", ar.id, b.id, {
        "framework": ar.framework, "project": str(ar.project_id), "overall": int(R["overall"]), "gaps": len(R["gaps"])})
    from ..core.events import emit
    emit("analysis.progress", {"run_id": str(ar.id), "framework": ar.framework, "status": "succeeded",
                               "overall": int(R["overall"]), "gap_count": len(R["gaps"])}, building_id=b.id)
    return ar


def schedule_enrichment(db: Session, ar: AnalysisRun) -> None:
    """AI findings for the run, after the commit and off the request thread. With AI disabled the run is complete
    without them."""
    if not get_settings().ai_enabled:
        ar.ai_status, ar.ai_summary = "unavailable", {"reason": "AI is disabled (AI_ENABLED=false)"}
        return
    from ..workers.tasks import dispatch_background, enrich_run
    ar.ai_status, ar.ai_summary = "pending", {}
    run_id = ar.id
    on_commit(db, lambda: dispatch_background(enrich_run, str(run_id)))


def _strategy(wb: dict, n: int) -> dict:
    return next((s for s in wb.get("S", []) if s.get("n") == n), {})


def _strategy_name(wb: dict, n: int) -> str:
    return str(_strategy(wb, n).get("name") or f"Strategy {n}")[:200]


def _strategy_phase(wb: dict, n: int) -> str | None:
    p = _strategy(wb, n).get("phase")
    return str(p)[:120] if p else None


def run(db: Session, b: Building, project: Project, framework: str, actor: Actor,
        tz_offset_minutes: int | None = None) -> AnalysisRun:
    return execute(db, queue(db, b, project, framework, actor, tz_offset_minutes), actor)


def results(ar: AnalysisRun) -> dict | None:
    """Stored results with NaN / Infinity restored, for the report renderer."""
    if ar.result is None:
        return None
    R = decode_nonfinite(ar.result.results)
    if isinstance(R.get("ts"), str):
        R["ts"] = datetime.fromisoformat(R["ts"])
    return R


def is_stale(db: Session, ar: AnalysisRun, b: Building, project: Project) -> bool:
    return ar.input_fingerprint != engine_inputs.current_fingerprint(db, b, project, ar.framework)


def run_out(db: Session, ar: AnalysisRun, b: Building | None = None, project: Project | None = None,
            with_results: bool = True) -> RunOut:
    R = results(ar) if with_results else None
    stale = is_stale(db, ar, b, project) if (b is not None and project is not None and ar.status == "succeeded") else None
    return RunOut(id=ar.id, building_id=ar.building_id, project_id=ar.project_id, framework=ar.framework, status=ar.status,
                  input_fingerprint=ar.input_fingerprint, error=ar.error, created_at=ar.created_at,
                  started_at=ar.started_at, finished_at=ar.finished_at,
                  overall=ar.result.overall if ar.result else None, stale=stale, ai_status=ar.ai_status,
                  results=nonfinite_to_none(R) if R is not None else None,
                  meta=ar.result.meta if ar.result else None)


def get(db: Session, b: Building, run_id: uuid.UUID) -> AnalysisRun:
    return AnalysisRepository(db).get(b.id, run_id)
