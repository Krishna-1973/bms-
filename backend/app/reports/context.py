"""Everything the expanded report templates show beyond the engine result: documents reviewed, the run's evidence layer,
categorised gaps, validated AI findings with their cited evidence, equipment, the savings basis, and the combined gap
table. Read from this building's rows only."""
from __future__ import annotations

import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..document_processing.constraints import existing_metering, manual_constraints
from ..document_processing.energy_report import display_rows as energy_display_rows
from ..document_processing.energy_report import energy_report_facts
from ..document_processing.manual import schedule_text
from ..engines import evidence_status as ev
from ..engines.airah import load_wb
from ..engines.gaps import PRIORITY
from ..engines.jsutil import Fmt, isfin
from ..models import AiFinding, AnalysisRun, Building, BuildingDocument, EquipmentItem, ExtractedDocumentData, IdentifiedGap
from ..services import profile_service, quantification
from ..services.evidence import DOMAIN_DISCIPLINE

CATEGORY_ORDER = {"Critical": 0, "High": 1, "Medium": 2, "Low": 3, "Informational": 4}
LAYER_SYSTEM = {"D": "Design", "S": "System", "B": "Subsystem", "N": "Sensor", "C": "Control"}
KIND_LABEL = {"electricity_bill": "Electricity bill", "gas_bill": "Gas bill", "water_bill": "Water bill",
              "manual": "Building manual", "matrix_airah": "AIRAH matrix", "matrix_g36": "G36 matrix",
              "pointlist": "BMS point list", "functional_description": "Functional description",
              "reference_standard": "Reference standard", "energy_audit": "Energy audit",
              "equipment_schedule": "Equipment schedule", "bms_export": "BMS export", "trend_log": "Trend log",
              "other": "Other document"}


def documents(db: Session, b: Building) -> list[dict]:
    rows = db.scalars(select(BuildingDocument).where(BuildingDocument.building_id == b.id)
                      .order_by(BuildingDocument.kind, BuildingDocument.created_at)).all()
    out = []
    for d in rows:
        s = d.summary or {}
        out.append({"id": str(d.id), "name": d.original_filename, "kind": d.kind, "kind_label": KIND_LABEL.get(d.kind, d.kind),
                    "status": d.status, "pages": d.page_count, "tables": s.get("tables") or 0, "chunks": s.get("chunks") or 0,
                    "sha256": d.sha256, "uploaded": d.created_at.strftime("%Y-%m-%d") if d.created_at else "",
                    "unreadable": s.get("unreadable_pages") or [], "ocr": s.get("ocr_pages") or [],
                    "applied_as": s.get("applied_as")})
    return out


def findings(db: Session, ar: AnalysisRun) -> list[dict]:
    rows = db.scalars(select(AiFinding).where(AiFinding.run_id == ar.id, AiFinding.building_id == ar.building_id)
                      .order_by(AiFinding.seq)).all()
    return [{"id": f.finding_id, "uuid": str(f.id), "framework": f.framework, "scope": f.scope, "ref": f.requirement_reference,
             "equipment": f.equipment, "title": f.finding_title, "expected": f.expected_condition,
             "actual": f.actual_condition, "gap": f.gap_description, "severity": f.rule_severity, "rule": f.rule,
             "ai_severity": f.ai_severity, "priority": f.priority, "confidence": f.confidence,
             "status": f.verification_status, "action": f.recommended_action, "verification": f.verification_method,
             "points": list(f.points_referenced or []), "validation": f.validation_status,
             "notes": list(f.validation_notes or []), "model": f.model,
             "evidence": [{"document_id": str(e.document_id) if e.document_id else None, "chunk_id": str(e.chunk_id) if e.chunk_id else None,
                           "document": e.document_name, "page": e.page, "sheet": e.sheet, "cell_range": e.cell_range,
                           "section": e.section, "quote": e.quote} for e in f.evidence]}
            for f in rows]


def _loc(e: dict) -> str:
    parts = []
    if e.get("page"):
        parts.append(f"p.{e['page']}")
    if e.get("sheet"):
        parts.append(f"{e['sheet']}!{e['cell_range']}" if e.get("cell_range") else e["sheet"])
    return ", ".join(parts) or (e.get("section") or "")[:60]


# engine evidence label -> (source kind, worksheet or field)
EVIDENCE_SHEET = {
    "Traceability sheet": ("matrix", "Traceability"), "Traceability": ("matrix", "Traceability"),
    "Traceability_Matrix": ("matrix", "Traceability_Matrix"), "G36 Traceability_Matrix": ("matrix", "Traceability_Matrix"),
    "G36 clause trace": ("matrix", "Traceability_Matrix"), "Point_Mapping": ("matrix", "Point_Mapping"),
    "Write Conflicts sheet": ("matrix", "Write Conflicts"), "G36 output owners": ("matrix", "Traceability_Matrix"),
    "Strategies sheet": ("matrix", "Strategies"), "Legend": ("matrix", "Legend (write rule)"),
    "Points register": ("register", ""), "Points register (Verified column)": ("register", "Verified column"),
    "Manual": ("manual", ""), "Manual (area)": ("manual", "floor area"), "Manual (hours)": ("manual", "occupied hours"),
    "Manual (equipment)": ("manual", "equipment"), "Bills": ("bills", ""),
    "G36 §5 sequences": ("standard", "§5 sequences"), "G36 §5.3": ("standard", "§5.3"),
}


def _source_names(framework: str, docs: list[dict]) -> dict[str, str]:
    def named(*kinds: str) -> str:
        ds = [d["name"] for d in docs if d["kind"] in kinds]
        return (ds[0] + (f" (+{len(ds) - 1})" if len(ds) > 1 else "")) if ds else ""

    g3 = framework == "G36"
    return {"matrix": named("matrix_g36" if g3 else "matrix_airah")
            or ("ASHRAE G36-2021 workbook (built-in)" if g3 else "AIRAH DA28 traceability matrix (built-in)"),
            "register": "BMS point register" + (f" ({named('pointlist', 'bms_export')})" if named("pointlist", "bms_export") else ""),
            "manual": named("manual", "functional_description") or "Building manual values entered in the app",
            "bills": named("electricity_bill", "gas_bill", "water_bill") or "Utility bills entered in the app",
            "standard": "ASHRAE Guideline 36-2021"}


def evidence_sources(labels: list[str], names: dict[str, str], strategy: int | None, tags: list[str]) -> list[dict]:
    """Where each engine evidence label comes from: document or register, worksheet, and the row (strategy or tags)."""
    out: list[dict] = []
    seen = set()
    for lab in labels:
        kind, sheet = EVIDENCE_SHEET.get(str(lab), ("", ""))
        if not kind:
            continue
        if kind in ("matrix", "register"):
            ref = f"strategy #{strategy}" if strategy and kind == "matrix" and sheet != "Write Conflicts" else \
                ", ".join(tags[:4]) + ("…" if len(tags) > 4 else "")
        else:
            ref = ""
        key = (kind, sheet, ref)
        if key not in seen:
            seen.add(key)
            out.append({"source": names[kind], "sheet": sheet, "ref": ref})
    return out


def _loc_txt(srcs: list[dict]) -> str:
    return "; ".join(" › ".join(x for x in (s["source"], s["sheet"], s["ref"]) if x) for s in srcs)


def gap_table(R: dict, wb: dict, gaps: list[IdentifiedGap], E: dict, fnds: list[dict], framework: str,
              docs: list[dict] | None = None) -> list[dict]:
    """The detailed gap table: engine gaps (deterministic) and validated AI findings, with every column of the brief."""
    W = load_wb(wb)
    strategies = {s["n"]: s for s in E.get("strategies", [])}
    names = _source_names(framework, docs or [])
    conf_tags = [c["tag"] for c in R.get("conf") or []]
    rows: list[dict] = []
    for g in gaps:
        s = strategies.get(g.strategy_n or 0)
        tag = (re.match(r"^(?:Sensor|Write point) (\S+)", g.title or "") or [None, None])[1]
        p = W["byTag"].get(tag or "") or {}
        if s:
            pts = s["points"]
            req = [x["tag"] for x in pts if x["status"] != ev.NOT_APPLICABLE]
            avail = [x["tag"] for x in pts if x["status"] in (ev.VERIFIED, ev.MAPPED_UNVERIFIED)]
            ver = [x["tag"] for x in pts if x["status"] == ev.VERIFIED]
            miss = [x["tag"] for x in pts if x["status"] == ev.MISSING]
        else:
            req, avail, ver, miss = ([tag], [], [], [tag]) if tag else ([], [], [], [])
        cat = g.category or g.priority
        labels = [str(x) for x in (g.evidence or [])]
        if tag:
            tags = [tag]
        elif any(lab in ("Write Conflicts sheet", "G36 output owners") for lab in labels):
            tags = conf_tags
        elif s:
            tags = miss
        elif (g.category_rule or "").startswith("G1"):
            tags = [x["tag"] for x in R.get("safe") or [] if x.get("s") == 0]
        else:
            tags = []
        srcs = evidence_sources(labels, names, g.strategy_n, tags)
        rows.append({
            "id": f"{framework}-G{g.seq:03d}", "source": "engine", "framework": framework,
            "ref": f"OEH #{g.strategy_n}" if g.strategy_n else (g.standard or LAYER_SYSTEM.get(g.layer, g.layer))[:80],
            "system": s["domain"] if s else LAYER_SYSTEM.get(g.layer, g.layer),
            "subsystem": p.get("sub") or g.discipline, "equipment": p.get("eq") or "",
            "requirement": g.standard or "", "expected": g.standard or "", "actual": g.observed or "",
            "required": req, "available": avail, "verified": ver, "missing": miss,
            "evidence_doc": "; ".join(dict.fromkeys(x["source"] for x in srcs)) or ", ".join(labels),
            "location": _loc_txt(srcs) or "point register / analysis", "sources": srcs, "evidence_labels": labels,
            "strategy": g.strategy_n, "layer": g.layer, "tag": tag,
            "status": g.evidence_status or "", "severity": cat, "priority": PRIORITY.get(cat, ""), "engine_priority": g.priority,
            "rule": g.category_rule or "", "explanation": g.observed or g.title, "title": g.title, "action": g.action or "",
            "verification": g.verification or "", "discipline": g.discipline,
            "value": g.annual_value, "unlock": g.unlock_value,
        })
    for f in fnds:
        s = None
        m = re.search(r"#\s*(\d+)", f["ref"]) if f["scope"] == "strategy" else None
        if m:
            s = strategies.get(int(m.group(1)))
        statuses = {}
        for x in (s["points"] if s else []):
            statuses[x["tag"]] = x["status"]
        for c in E.get("clauses", []):
            if c.get("ref") == f["ref"]:
                for x in c.get("inputs", []) + c.get("outputs", []):
                    statuses[x["tag"]] = x["status"]
        pts = f["points"]
        e0 = f["evidence"][0] if f["evidence"] else {}
        rows.append({
            "id": f["id"], "source": "ai", "framework": f["framework"], "ref": f["ref"],
            "system": s["domain"] if s else "G36 sequence", "subsystem": "", "equipment": f["equipment"] or "",
            "requirement": f["expected"], "expected": f["expected"], "actual": f["actual"],
            "required": pts, "available": [t for t in pts if statuses.get(t) in (ev.VERIFIED, ev.MAPPED_UNVERIFIED)],
            "verified": [t for t in pts if statuses.get(t) == ev.VERIFIED],
            "missing": [t for t in pts if statuses.get(t) == ev.MISSING],
            "evidence_doc": e0.get("document") or "—", "location": _loc(e0) if e0 else "—",
            "sources": [{"source": e.get("document") or "—", "sheet": _loc(e), "ref": ""} for e in f["evidence"]],
            "evidence_labels": [], "strategy": s["n"] if s else None, "layer": "", "tag": None,
            "status": f["status"], "severity": f["severity"], "priority": f["priority"], "engine_priority": "",
            "rule": f["rule"], "explanation": f["gap"], "title": f["title"], "action": f["action"],
            "verification": f["verification"],
            "discipline": DOMAIN_DISCIPLINE.get(s["domain"], "BMS controls") if s else "BMS controls",
            "value": None, "unlock": None, "evidence": f["evidence"], "notes": f["notes"],
        })
    rows.sort(key=lambda r: (CATEGORY_ORDER.get(r["severity"], 9), r["source"] != "engine", r["id"]))
    return rows


def equipment(db: Session, b: Building) -> list[dict]:
    rows = db.scalars(select(EquipmentItem).where(EquipmentItem.building_id == b.id)
                      .order_by(EquipmentItem.equipment_type, EquipmentItem.name)).all()
    return [{"name": e.name, "code": e.equipment_code, "type": e.equipment_type, "quantity": e.quantity,
             "capacity": e.capacity, "unit": e.capacity_unit, "location": e.location, "manufacturer": e.manufacturer,
             "source": e.source, "page": e.page, "sheet": e.sheet, "quote": e.quote, "status": e.evidence_status,
             "verification": e.verification_status, "tags": sorted(x.tag for x in e.point_links),
             "strategies": sorted(x.strategy_n for x in e.strategy_links)} for e in rows]


def _months(first: str, last: str) -> list[str]:
    y, m = map(int, first.split("-"))
    out = []
    while f"{y:04d}-{m:02d}" <= last and len(out) < 120:
        out.append(f"{y:04d}-{m:02d}")
        m += 1
        if m > 12:
            y, m = y + 1, 1
    return out


def monthly_series(db: Session, b: Building, utility: str) -> dict:
    """Monthly consumption from the stored bills; a month without a bill is None (shown as a gap, never as zero)."""
    ub = profile_service.utility_bills(db, b, utility)
    field = "kl" if utility == "water" else "kwh"
    vals: dict[str, float | None] = {}
    for r in ub.rows:
        k = r.period[:7]
        if re.match(r"^\d{4}-\d{2}$", k) and k not in vals:
            vals[k] = getattr(r, field)
    keys = sorted(vals)
    labels = _months(keys[0], keys[-1]) if keys else []
    return {"labels": labels, "values": [vals.get(k) for k in labels], "missing": ub.missing_months,
            "duplicates": ub.duplicate_periods, "months": ub.months, "measured": ub.measured_months,
            "complete_year": ub.complete_year, "unit": "kL" if utility == "water" else "kWh"}


def narrative_values(R: dict, E: dict, q: dict, gaps: list[IdentifiedGap]) -> tuple[dict[str, str], dict[str, str]]:
    """Placeholder -> formatted engine figure, and placeholder -> meaning. Money is NOT QUANTIFIED without a baseline."""
    f = Fmt(R.get("currency") or "£|en-GB")
    F = R.get("F") or {}
    quant = q["quantified"]

    priced = q.get("priced", quant)

    def money(v: Any) -> str:
        if quant and not priced:
            return quantification.TARIFF_NEEDED
        return quantification.money(v, f.short, quant)

    def num(v: Any, d: int = 0) -> str:
        return f.fmt(v, d) if isfin(v) else "not available"

    def score(v: Any) -> str:
        return f"{round(v)}/100" if isfin(v) else "not available"

    cats = {k: sum(1 for g in gaps if g.category == k) for k in CATEGORY_ORDER}
    pay = F.get("payYr")
    sc = R["scores"]
    vals = {
        "overall_score": score(R["overall"]),
        "design_score": score(sc["D"]), "system_score": score(sc["S"]), "subsystem_score": score(sc["B"]),
        "sensor_score": score(sc["N"]), "control_score": score(sc["C"]),
        "annual_savings": money(F.get("sav")), "energy_savings_kwh": f"{num(R.get('totK'))} kWh" if quant else "NOT QUANTIFIED",
        "npv": money(F.get("npv")),
        "payback": ("NOT QUANTIFIED" if not quant else quantification.TARIFF_NEEDED if not priced else "not reached" if not isfin(pay) else
                    "immediate" if pay == 0 else f"{f.fmt(pay, 1)} years"),
        "carbon_savings": f"{num(F.get('co2Sav'))} t CO2e/yr" if quant else "NOT QUANTIFIED",
        "eui": f"{num(R.get('EUI'))} kWh/m²·yr", "benchmark_eui": f"{num((R.get('S') or {}).get('bench'))} kWh/m²·yr",
        "energy_basis": q["label"],
        "strategies_applicable": str(len(R.get("appS") or [])),
        "strategies_active": str(sum(1 for s in R.get("strat", []) if s.get("app") and s.get("status") in ("active", "unverified"))),
        "points_required": str(R.get("reqN", 0)), "points_missing": str(R.get("missN", 0)),
        "points_verified": str((E.get("points") or {}).get("VERIFIED", 0)),
        "points_unverified": str((E.get("points") or {}).get("MAPPED_UNVERIFIED", 0)),
        "critical_gaps": str(cats["Critical"]), "high_gaps": str(cats["High"]), "total_gaps": str(len(gaps)),
        "conflicts": str(len(E.get("conflicts") or [])),
    }
    if E.get("clause_summary"):
        cs = E["clause_summary"]
        vals["g36_clauses_applicable"] = str(cs["applicable"])
        vals["g36_clauses_missing"] = str(cs["by_status"].get("MISSING", 0))
    desc = {
        "overall_score": "overall HVAC effectiveness score", "design_score": "design effectiveness",
        "system_score": "system effectiveness", "subsystem_score": "subsystem effectiveness",
        "sensor_score": "sensor effectiveness", "control_score": "control effectiveness",
        "annual_savings": "identified annual savings", "energy_savings_kwh": "identified annual electricity savings",
        "npv": "net present value over the analysis horizon", "payback": "simple payback",
        "carbon_savings": "carbon avoided per year", "eui": "energy use intensity", "benchmark_eui": "benchmark intensity",
        "energy_basis": "basis of the energy figures", "strategies_applicable": "applicable optimisation strategies",
        "strategies_active": "strategies running today", "points_required": "required BMS points",
        "points_missing": "required BMS points missing", "points_verified": "points verified on site",
        "points_unverified": "points mapped but not verified", "critical_gaps": "Critical gaps",
        "high_gaps": "High gaps", "total_gaps": "gaps identified", "conflicts": "conflicting-evidence items",
        "g36_clauses_applicable": "applicable G36 clauses", "g36_clauses_missing": "G36 clauses with missing points",
    }
    return vals, desc


def build(db: Session, b: Building, ar: AnalysisRun, R: dict, gaps: list[IdentifiedGap], basis_evidence: dict | None = None) -> dict:
    E = ar.evidence or {}
    wb = (ar.inputs or {}).get("wb")
    if not wb:
        from ..engines.airah import default_workbook
        wb = default_workbook(ar.framework)
    q = quantification.basis(R, basis_evidence or E)
    fnds = findings(db, ar)
    p = b.profile
    bills = {u: monthly_series(db, b, u) for u in ("electricity", "gas", "water")}
    vals, desc = narrative_values(R, E, q, gaps)
    docs = documents(db, b)
    W = load_wb(wb)
    # the stored page texts of the uploaded files (profile.bill_text is only the merged monthly table)
    pages_of = lambda kind: [  # noqa: E731
        "\n".join(d.pages or []) for d in db.scalars(select(BuildingDocument).where(
            BuildingDocument.building_id == b.id, BuildingDocument.kind == kind).order_by(BuildingDocument.created_at))]
    efacts: dict = {}
    for text in pages_of("electricity_bill"):
        efacts = energy_report_facts(text)
        if efacts:
            break
    man_pages = next(iter(d.pages for d in db.scalars(select(BuildingDocument).where(
        BuildingDocument.building_id == b.id, BuildingDocument.kind == "manual").order_by(BuildingDocument.created_at.desc()))
        if d.pages), [])
    # Prefer profile, then the electricity report, then facts already read from the BMS manual (code + AI).
    man_facts: dict[str, str] = {}
    for row in db.scalars(select(ExtractedDocumentData).where(ExtractedDocumentData.building_id == b.id)
                          .order_by(ExtractedDocumentData.created_at.desc())):
        if row.field and row.value and row.field not in man_facts:
            man_facts[row.field] = str(row.value).strip()
    from ..document_processing.manual import find_cover_address, parse_site
    cover = parse_site(p.manual_text or "", p.manual_name or "")
    if cover.get("address"):
        man_facts.setdefault("address", str(cover["address"]))
    elif addr := find_cover_address(p.manual_text or ""):
        man_facts.setdefault("address", addr)
    address = p.address or efacts.get("address") or man_facts.get("address")
    bms = p.bms_platform or man_facts.get("bms_platform")
    controls = p.control_systems or man_facts.get("control_systems")
    hvac = list(p.hvac_system_types or []) or (
        [x.strip() for x in re.split(r",|;", man_facts["hvac_system_types"]) if x.strip()]
        if man_facts.get("hvac_system_types") else [])
    building_type = p.building_type or man_facts.get("building_type")
    floors = p.floors
    if floors is None and man_facts.get("floors"):
        m = re.search(r"\d+", man_facts["floors"])
        floors = int(m.group(0)) if m else None
    site_rows = energy_display_rows(efacts)
    sched = schedule_text(p.manual_text or "")
    if p.hours:
        site_rows.append(("Operating hours", f"{p.hours:g} h/week", "Entered in Site settings"))
    elif sched:
        site_rows.append(("Operating hours", f"Run schedule {sched}; days and weekly hours are not stated, so {R['S']['hours']:g} h/week "
                          "is assumed", "Building manual (unverified)"))
    elif man_facts.get("operating_hours"):
        site_rows.append(("Operating hours", man_facts["operating_hours"], "Building manual (unverified)"))
    extraction_still_running = False
    for d in db.scalars(select(BuildingDocument).where(BuildingDocument.building_id == b.id)):
        if d.status in ("uploaded", "processing"):
            extraction_still_running = True
            break
        ai_ex = ((d.summary or {}).get("ai_extraction") or {})
        # Only the facts pass blocks the report. Equipment can stay queued while another
        # document uses the model; that must not stamp a red banner on finished reports.
        if ai_ex.get("status") in ("queued", "running") and not ai_ex.get("facts_done"):
            extraction_still_running = True
            break
    return {
        "point_meta": {t: {"sub": p.get("sub") or "", "obj": p.get("obj") or "", "eq": p.get("eq") or "",
                           "unit": p.get("unit") or ""} for t, p in W["byTag"].items()},
        "energy_facts": efacts, "site_rows": site_rows,
        "constraints": manual_constraints(p.manual_text or "", man_pages), "metering": existing_metering(p.manual_text or ""),
        "building": {"id": str(b.id), "name": b.name, "address": address, "type": building_type, "floors": floors,
                     "occupancy": p.occupancy, "energy_sources": list(p.energy_sources or []),
                     "hvac": hvac, "bms": bms, "controls": controls,
                     "area": p.area, "hours": p.hours},
        "documents": docs, "run_evidence": E, "findings": fnds, "equipment": equipment(db, b),
        "quant": q, "utility_quant": quantification.utility_basis(R), "bills": bills,
        "gap_rows": gap_table(R, wb, gaps, E, fnds, ar.framework, docs),
        "categories": {k: sum(1 for g in gaps if g.category == k) for k in CATEGORY_ORDER},
        "narrative_values": vals, "narrative_desc": desc,
        "extraction_still_running": extraction_still_running,
    }
