"""The deterministic evidence layer of an analysis run, stored on analysis_runs.evidence: per-strategy breakdown, G36
clause findings (or the rows of an active imported requirement set), conflicts, gap categories, point counts and the
document coverage the run could draw on. Computed with the run from the statuses saved after it."""
from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..engines import evidence_status as ev
from ..engines.airah import load_wb
from ..engines.airah.breakdown import strategy_breakdown
from ..engines.ashrae_g36.catalogue import g36_equip
from ..engines.ashrae_g36.clause_findings import clause_findings, requirement_findings
from ..engines.ashrae_g36.clause_findings import summary as clause_summary
from ..engines.gaps import categorise
from ..models import Building, BuildingDocument, DocumentChunk, RequirementSet
from ..repositories import EquipmentRepository, ExtractedDataRepository, MappingRepository
from . import conflicts as conflict_rules

VERSION = 1


def _compact(points: list[dict]) -> list[dict]:
    """Live points only (not-applicable ones are in the counts); flags only when set."""
    return [{"tag": p["tag"], "status": p["status"], **{k: True for k in ("auto_mapped", "safety") if p[k]}}
            for p in points if p["status"] != ev.NOT_APPLICABLE]


def active_requirement_set(db: Session, project_id: Any, framework: str) -> RequirementSet | None:
    return db.scalars(select(RequirementSet).where(RequirementSet.project_id == project_id,
                                                   RequirementSet.framework == framework,
                                                   RequirementSet.active.is_(True))
                      .order_by(RequirementSet.version.desc())).first()


def coverage(db: Session, b: Building) -> dict:
    docs = db.execute(select(BuildingDocument.kind, BuildingDocument.status, func.count())
                      .where(BuildingDocument.building_id == b.id)
                      .group_by(BuildingDocument.kind, BuildingDocument.status)).all()
    chunks, embedded = db.execute(select(func.count(DocumentChunk.id), func.count(DocumentChunk.embedding_model))
                                  .where(DocumentChunk.building_id == b.id)).one()
    kinds: dict[str, int] = {}
    statuses: dict[str, int] = {}
    for k, s, n in docs:
        kinds[k] = kinds.get(k, 0) + n
        statuses[s] = statuses.get(s, 0) + n
    return {"documents": sum(kinds.values()), "kinds": kinds, "statuses": statuses, "chunks": int(chunks or 0),
            "embedded_chunks": int(embedded or 0)}


def compute(db: Session, b: Building, project_id: Any, framework: str, R: dict, wb: dict, st: dict[str, dict],
            cst: dict[str, str] | None, manual_text: str) -> dict:
    W = load_wb(wb)
    methods = {m.tag: m.method for m in MappingRepository(db).for_framework(b.id, framework)}
    strategies = strategy_breakdown(R, wb, st, methods)
    eq_on = g36_equip(manual_text or "") if framework == "G36" else None
    clauses: list[dict] = []
    req_set = None
    if framework == "G36":
        req_set = active_requirement_set(db, project_id, framework)
        clauses = (requirement_findings(list(req_set.items or []), st, W["byTag"], methods, cst) if req_set
                   else clause_findings(eq_on or {}, st, cst, W["byTag"], methods))
    facts = [{"field": f.field, "value": f.value, "numeric_value": f.numeric_value, "unit": f.unit, "page": f.page,
              "quote": f.quote, "document_id": f.document_id, "source_name": f.source_name,
              "verification_status": f.verification_status} for f in ExtractedDataRepository(db).for_building(b.id)]
    equipment = [{"id": e.id, "name": e.name, "equipment_type": e.equipment_type,
                  "verification_status": e.verification_status} for e in EquipmentRepository(db).list(b.id)]
    found = conflict_rules.detect(strategies, st, clauses, facts, equipment, eq_on)
    by_strategy: dict[int, list[str]] = {}
    for c in found:
        if c.get("strategy"):
            by_strategy.setdefault(int(c["strategy"]), []).append(c["id"])
    for s in strategies:
        if by_strategy.get(s["n"]) and s["evidence_status"] != ev.NOT_APPLICABLE:
            s["evidence_status"], s["conflicts"] = ev.CONFLICTING, by_strategy[s["n"]]
        s["points"] = [{k: p[k] for k in ("tag", "desc", "role", "rw", "status", "auto_mapped", "auto_na", "safety")}
                       for p in s["points"]]
    for i, c in enumerate(clauses):
        if c["applicable"]:
            c["inputs"], c["outputs"] = _compact(c["inputs"]), _compact(c["outputs"])
        else:
            clauses[i] = {k: c[k] for k in ("id", "ref", "sec", "title", "applicable", "na_reason", "evidence_status")}
    gap_cats = categorise(R, W, {s["n"]: s["evidence_status"] for s in strategies})
    all_pts = [ev.point_record(p["tag"], st.get(p["tag"]), methods.get(p["tag"]), p) for p in W["P"]]
    strat_by: dict[str, int] = {k: 0 for k in ev.STATUSES}
    for s in strategies:
        strat_by[s["evidence_status"]] += 1
    return {
        "version": VERSION, "framework": framework,
        "strategies": strategies, "strategy_summary": strat_by,
        "clauses": clauses, "clause_summary": clause_summary(clauses) if clauses else None,
        "requirement_set": {"id": str(req_set.id), "name": req_set.name, "version": req_set.version,
                            "items": req_set.n_items} if req_set else None,
        "conflicts": found, "gap_categories": gap_cats,
        "points": ev.counts(all_pts), "coverage": coverage(db, b),
        "energy_basis": R.get("billSrc") or "none",
    }
