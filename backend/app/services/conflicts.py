"""Conflicting-evidence detector. A conflict is two sources that disagree; it is reported, never resolved automatically.
Pure functions over plain dicts so the engine layer and the tests can call them without a database.

Rules
    K1 manual_vs_register   the manual describes a strategy as in use, but a person marked all of its outputs N/A
    K2 test_vs_points       a clause test is recorded as passed, but points the clause needs are not mapped
    K3 facts_disagree       two documents give different values for the same building fact (neither rejected)
    K4 equipment_vs_basis   equipment confirmed in the inventory, but the manual text does not enable its G36 equipment
                            group, so its points were set N/A automatically
"""
from __future__ import annotations

from typing import Any

# inventory equipment_type -> G36 equipment groups that cover it
G36_GROUPS = {"chiller": ("CHW",), "cooling_tower": ("CHW",), "boiler": ("HW",),
              "ahu": ("AHU-MZ", "AHU-SZ", "AHU-DFDD"), "vav": ("VAV-CO", "VAV-RH", "FPTU", "DD-IN", "DD-DIS"),
              "fcu": ("FCU",), "exhaust": ("EF",)}
NUMERIC_TOLERANCE = 0.02


def _c(cid: str, rule: str, title: str, detail: str, sources: list[dict[str, Any]], **scope: Any) -> dict:
    return {"id": cid, "rule": rule, "title": title, "detail": detail, "sources": sources, **scope}


def strategy_conflicts(strategies: list[dict], st: dict[str, dict]) -> list[dict]:
    out = []
    for s in strategies:
        outs = [p for p in s.get("points", []) if p.get("role") == "Output"]
        if s.get("manual", {}).get("state") != "yes" or not outs:
            continue
        if all(int((st.get(p["tag"]) or {}).get("s") or 0) == 3 and (st.get(p["tag"]) or {}).get("user") for p in outs):
            out.append(_c(f"K1-S{s['n']}", "K1-manual-vs-register", f"#{s['n']} {s.get('name')}: manual and register disagree",
                          "The manual describes this strategy as in use, but every output point is marked not applicable "
                          "in the register.",
                          [{"kind": "manual", "quote": s["manual"].get("quote") or ""},
                           {"kind": "register", "tags": [p["tag"] for p in outs]}], strategy=s["n"]))
    return out


def clause_conflicts(clauses: list[dict]) -> list[dict]:
    return [_c(f"K2-{c['id']}", "K2-test-vs-points", f"{c['ref']}: test passed but points are missing",
               f"The clause test is recorded as '{c['test_record']}', but {len(c['missing'])} required point(s) are not "
               "mapped.", [{"kind": "test_record", "value": c["test_record"]}, {"kind": "register", "tags": c["missing"]}],
               clause=c["id"])
            for c in clauses if c.get("evidence_status") == "CONFLICTING" and c.get("test") == "pass"]


def _same(a: dict, b: dict) -> bool:
    x, y = a.get("numeric_value"), b.get("numeric_value")
    if isinstance(x, (int, float)) and isinstance(y, (int, float)):
        return abs(x - y) <= NUMERIC_TOLERANCE * max(abs(x), abs(y), 1e-9)
    return str(a.get("value") or "").strip().lower() == str(b.get("value") or "").strip().lower()


def fact_conflicts(facts: list[dict]) -> list[dict]:
    by: dict[str, list[dict]] = {}
    for f in facts:
        if f.get("verification_status") == "rejected":
            continue
        by.setdefault(f["field"], []).append(f)
    out = []
    for field, fs in sorted(by.items()):
        distinct: list[dict] = []
        for f in fs:
            if not any(_same(f, d) for d in distinct):
                distinct.append(f)
        docs = {str(f.get("document_id") or f.get("source_name")) for f in distinct}
        if len(distinct) > 1 and len(docs) > 1:
            out.append(_c(f"K3-{field}", "K3-facts-disagree", f"Building fact '{field}' differs between documents",
                          "; ".join(f"{d.get('source_name')}: {d.get('value')}{' ' + d['unit'] if d.get('unit') else ''}"
                                    for d in distinct),
                          [{"kind": "document", "document_id": str(d.get("document_id") or ""), "source": d.get("source_name"),
                            "page": d.get("page"), "quote": d.get("quote") or "", "value": d.get("value")}
                           for d in distinct], field=field))
    return out


def equipment_conflicts(equipment: list[dict], eq_on: dict[str, bool] | None) -> list[dict]:
    if not eq_on:
        return []
    out = []
    for e in equipment:
        groups = G36_GROUPS.get(e.get("equipment_type") or "")
        if e.get("verification_status") != "confirmed" or not groups or any(eq_on.get(g) for g in groups):
            continue
        out.append(_c(f"K4-{e.get('id')}", "K4-equipment-vs-basis", f"{e.get('name')}: confirmed but not in the G36 basis",
                      "The inventory confirms this equipment, but the manual text does not enable its G36 equipment group "
                      f"({', '.join(groups)}); those points were set not applicable automatically.",
                      [{"kind": "equipment", "id": str(e.get("id")), "name": e.get("name")}], equipment=str(e.get("id"))))
    return out


def detect(strategies: list[dict], st: dict[str, dict], clauses: list[dict], facts: list[dict], equipment: list[dict],
           eq_on: dict[str, bool] | None) -> list[dict]:
    return (strategy_conflicts(strategies, st) + clause_conflicts(clauses) + fact_conflicts(facts)
            + equipment_conflicts(equipment, eq_on))
