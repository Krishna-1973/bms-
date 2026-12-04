"""Adapters between the normalised tables and the engines' original input shape.

The engines still receive exactly what the browser app passed to run():
    {basis, wb, st: {tag: {s, ref, user, auto}}, cst, site, texts: {bills, gas, water, manual}, finance, nabers, ts}
built here from building_profiles, the project's financial_assumptions, point_mappings and the active matrix_upload.
"""
from __future__ import annotations

import copy
import hashlib
import json
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..engines.airah import default_workbook
from ..engines.jsutil import encode_nonfinite, isfin
from ..models import Building, BuildingDocument, BuildingProfile, MatrixUpload, PointMapping, Project
from ..models.base import utcnow
from ..repositories import MappingRepository, MatrixRepository
from . import catalogue_service

NUMERIC = ("area", "hours", "bench", "hvac", "dem", "rate", "gas_heat", "gas_rate", "tower_w", "wat_rate")
FINANCE_FORM_DEFAULTS = {"no_capex": True, "pt": 600, "cx": 4000, "plat": 1.5, "tar": 5000, "esc": 5, "disc": 10, "yrs": 10,
                         "grid": 0.208, "gas_co2": 0.183}


def site_dict(p: BuildingProfile) -> dict[str, Any]:
    d: dict[str, Any] = {"name": p.site_name, "currency": p.currency or "£|en-GB", "user_fields": list(p.user_fields or [])}
    for k in NUMERIC:
        d[k] = getattr(p, k)
    d.update(nabers_on=p.nabers_on, nabers_type=p.nabers_type, nabers_ref=p.nabers_ref)
    return d


def write_site(p: BuildingProfile, site: dict) -> None:
    p.site_name = site.get("name")
    if site.get("currency"):
        p.currency = site["currency"]
    for k in NUMERIC:
        v = site.get(k)
        setattr(p, k, float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and isfin(v) else None)


AU_GRID = 0.64  # kg CO2e/kWh, grid electricity in NSW (Scope 2, NGA Factors); 0.208 is the old shipped default
IN_GRID = 0.71  # kg CO2e/kWh, Indian grid (CEA CO2 baseline database, rounded as in the original tool)


def finance_for(project: Project, currency: str | None) -> dict[str, Any]:
    """The finance settings for a run. An Australian-dollar building that still has the shipped 0.208 grid factor (set by
    nobody) gets the NSW grid factor instead (D13): 0.208 understates Australian grid carbon about threefold."""
    s = finance_settings(project)
    if (currency or "").startswith("A$") and s.get("grid") in (None, 0.208):
        s["grid"] = AU_GRID
    elif (currency or "").startswith("₹") and s.get("grid") in (None, 0.208):
        # 0.208 is the UK factor; an Indian-rupee building gets the Indian grid factor (the original tool's 0.71)
        s["grid"] = IN_GRID
    return s


def finance_settings(project: Project) -> dict[str, Any]:
    a = project.assumptions
    return a.as_settings() if a is not None else dict(FINANCE_FORM_DEFAULTS)


def workbook(m: MatrixUpload | None, framework: str) -> dict:
    return m.workbook if m is not None and m.workbook else default_workbook(framework)


def statuses(db: Session, building_id: uuid.UUID, framework: str) -> dict[str, dict]:
    return {m.tag: {"s": m.status, "ref": m.ref or "", "user": bool(m.user), "auto": bool(m.auto)}
            for m in MappingRepository(db).for_framework(building_id, framework)}


def save_statuses(db: Session, building_id: uuid.UUID, framework: str, st: dict[str, dict], method: str | None = None,
                  replace: bool = False, actor: str | None = None) -> dict[str, tuple[int, int]]:
    """Write ST back to point_mappings. Rows whose status or reference changed take `method` (an engine auto N/A takes
    'auto_na'); unchanged rows keep theirs. Returns {tag: (old status, new status)} for the rows that changed."""
    repo = MappingRepository(db)
    existing = repo.by_tag(building_id, framework)
    changed: dict[str, tuple[int, int]] = {}
    if replace:
        for tag, gone in existing.items():
            if tag not in st:
                db.delete(gone)
    for tag, v in st.items():
        s, ref = int(v.get("s") or 0), str(v.get("ref") or "")[:300]
        row: PointMapping | None = existing.get(tag)
        if row is None:
            row = PointMapping(building_id=building_id, framework=framework, tag=tag, status=0, ref="", method="default")
            db.add(row)
            old = None
        else:
            old = row.status
        if old != s or row.ref != ref:
            if old is not None and old != s:
                changed[tag] = (old, s)
            if v.get("auto") and s == 3:
                row.method = "auto_na"
            elif method == "pointlist" and s == 2:
                # a point-list match never verifies; a point verified earlier keeps the method that verified it
                row.method = row.method if row.method not in ("pointlist", "default") else "manual"
            elif method:
                row.method = method
            elif row.method == "auto_na":
                row.method = "default"
            if s == 2 and old != 2:
                row.verified_by, row.verified_at = actor, utcnow()
            elif s != 2:
                row.verified_by, row.verified_at = None, None
        if s == 2 and row.method == "pointlist":
            row.method = "manual"
        row.status, row.ref = s, ref
        row.user, row.auto = bool(v.get("user")), bool(v.get("auto"))
    db.flush()
    return changed


def build_input(db: Session, b: Building, project: Project, framework: str, ts: datetime) -> dict:
    p = b.profile
    m = MatrixRepository(db).active(b.id, framework)
    man_doc = db.scalars(select(BuildingDocument).where(
        BuildingDocument.building_id == b.id, BuildingDocument.kind == "manual")
        .order_by(BuildingDocument.created_at.desc())).first()
    man_pages = list(man_doc.pages) if man_doc is not None and man_doc.pages else None
    # profile.bill_text is the merged monthly table, so the report's own "Total" line is not in it: read it from the
    # one uploaded electricity report (Fix 13), so the engine and the report state the same annual kWh
    stated_annual = None
    bill_docs = list(db.scalars(select(BuildingDocument).where(
        BuildingDocument.building_id == b.id, BuildingDocument.kind == "electricity_bill")))
    if len(bill_docs) == 1 and bill_docs[0].pages:
        from ..document_processing.energy_report import energy_report_facts
        stated_annual = energy_report_facts("\n".join(bill_docs[0].pages)).get("annual_kwh")
    return {
        "stated_annual_kwh": stated_annual,
        "basis": framework,
        "wb": workbook(m, framework),
        "st": statuses(db, b.id, framework),
        "cst": dict(m.clause_status or {}) if m else {},
        "site": {**site_dict(p), "name": p.site_name or b.name},
        "texts": {"bills": p.bill_text or "", "gas": p.gas_text or "", "water": p.water_text or "",
                  "manual": p.manual_text or ""},
        "finance": finance_for(project, p.currency),
        "nabers": {"on": p.nabers_on, "type": p.nabers_type, "ref": p.nabers_ref},
        "ts": ts,
        "_manual_pages": man_pages,  # page numbers for evidence only; not part of the result fingerprint
        "_matrix": {"id": str(m.id) if m else None, "source": m.source if m else "default", "custom": bool(m and m.workbook)},
    }

def snapshot(inp: dict) -> dict:
    """JSON copy of the inputs for analysis_runs.inputs (the default workbook is referenced, not copied)."""
    snap = {k: copy.deepcopy(v) for k, v in inp.items() if k not in ("wb", "ts", "_manual_pages")}
    snap["ts"] = inp["ts"].isoformat()
    if inp["_matrix"]["custom"]:
        snap["wb"] = inp["wb"]
    snap["catalogue_version"] = catalogue_service.catalogue_version()
    return encode_nonfinite(snap)


def fingerprint(inp: dict) -> str:
    """sha256 of everything the result depends on except the run time. Computed on the statuses as they are saved after
    the run (the engine's auto N/A is applied), so re-reading the building straight after a run gives the same value."""
    body = {k: v for k, v in inp.items() if k not in ("ts", "wb", "_manual_pages")}
    body["_matrix"] = {"id": inp["_matrix"]["id"]}
    body["wb_sha"] = hashlib.sha256(json.dumps(inp["wb"], sort_keys=True, default=str).encode()).hexdigest()
    body["catalogue_version"] = catalogue_service.catalogue_version()
    raw = json.dumps(_canon(encode_nonfinite(body)), sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(raw.encode()).hexdigest()


def _canon(v: Any) -> Any:
    """Numbers as floats: a value written as 75 is read back from a Float column as 75.0."""
    if isinstance(v, dict):
        return {k: _canon(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_canon(x) for x in v]
    if isinstance(v, int) and not isinstance(v, bool):
        return float(v)
    return v


def current_fingerprint(db: Session, b: Building, project: Project, framework: str) -> str:
    return fingerprint(build_input(db, b, project, framework, datetime.now()))
