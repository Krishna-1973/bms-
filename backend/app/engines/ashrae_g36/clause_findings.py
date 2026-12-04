"""Clause-level G36 evidence: one record per sequence clause (embedded catalogue) or per row of an imported requirement
set. Uses the same applicability and point expansion as the engine's clause readiness (clauses.py); it does not change
any score.

VERIFIED needs every live point verified and a passing clause test record; points verified without a test record are
MAPPED_UNVERIFIED. A passing test record with required points unmapped is CONFLICTING."""
from __future__ import annotations

from .. import evidence_status as ev
from .. import reference as ref
from ..jsutil import test
from .catalogue import g36_clause_on, g36_clauses_prepped

SAFETY_TYPES = ("Safety/Protection",)


def _test_state(s: str) -> str:
    if not s or test(r"not started", s):
        return "none"
    if test(r"pass|pre-?functional ok", s):
        return "pass"
    if test(r"fail", s):
        return "fail"
    return "in_progress"


def clause_findings(eq_on: dict[str, bool], ST: dict[str, dict], cst: dict[str, str] | None, by_tag: dict[str, dict],
                    methods: dict[str, str]) -> list[dict]:
    G = ref.g36()
    cst = cst or {}
    out: list[dict] = []
    for c in g36_clauses_prepped():
        on = g36_clause_on(c, eq_on)
        ins = [ev.point_record(t, ST.get(t), methods.get(t), by_tag.get(t), "Input") for t in dict.fromkeys(c["ii"])]
        outs = [ev.point_record(t, ST.get(t), methods.get(t), by_tag.get(t), "Output") for t in dict.fromkeys(c["oo"])
                if t not in c["ii"]]
        pts = [p for p in ins + outs if p["tag"] in ST]
        live = [p for p in pts if p["status"] != ev.NOT_APPLICABLE]
        ts = _test_state(cst.get(c["id"]) or "")
        missing = [p["tag"] for p in live if p["status"] == ev.MISSING]
        conflicting = ts == "pass" and bool(missing)
        applicable = on and bool(live)
        status = ev.aggregate([p["status"] for p in pts], applicable=applicable, conflicting=conflicting,
                              tested_pass=ts == "pass")
        out.append({
            "id": c["id"], "ref": c["id"].removeprefix("G36-"), "sec": c["sec"], "sec_name": G["SEC"].get(c["sec"]) or c["sec"],
            "title": c.get("ti") or "", "type": c.get("ty") or "", "equipment": list(c["eqs"]),
            "applicable": applicable,
            "na_reason": None if applicable else ("equipment not present" if not on else "every point is not applicable"),
            "safety": (c.get("ty") in SAFETY_TYPES) or any(p["safety"] for p in live),
            "point_ready": bool(live) and not missing, "test": ts, "test_record": cst.get(c["id"]) or "",
            "evidence_status": status, "missing": missing, "counts": ev.counts(pts),
            "inputs": ins, "outputs": outs, "source": "catalogue",
        })
    return out


def requirement_findings(items: list[dict], ST: dict[str, dict], by_tag: dict[str, dict], methods: dict[str, str],
                         cst: dict[str, str] | None = None) -> list[dict]:
    """Rows of an imported requirement set. A row lists point tags (matched to the register by tag or by the G36 short
    tag); a row with no matched points relies on documents only and stays MISSING until evidence is cited."""
    cst = cst or {}
    by_stag: dict[str, str] = {}
    for t, p in by_tag.items():
        if p.get("stag"):
            by_stag.setdefault(str(p["stag"]).upper(), t)
    out: list[dict] = []
    for it in items:
        tags: list[str] = []
        for raw in it.get("points") or []:
            k = str(raw).strip()
            t = k if k in ST else by_stag.get(k.upper())
            if t and t not in tags:
                tags.append(t)
        pts = [ev.point_record(t, ST.get(t), methods.get(t), by_tag.get(t)) for t in tags]
        live = [p for p in pts if p["status"] != ev.NOT_APPLICABLE]
        rid = str(it.get("ref") or "")
        ts = _test_state(cst.get(f"G36-{rid}") or cst.get(rid) or "")
        missing = [p["tag"] for p in live if p["status"] == ev.MISSING]
        status = ev.aggregate([p["status"] for p in pts], conflicting=ts == "pass" and bool(missing),
                              tested_pass=ts == "pass")
        out.append({
            "id": f"REQ-{rid}" if rid else f"REQ-{len(out) + 1}", "ref": rid, "sec": it.get("section") or "",
            "sec_name": it.get("section_name") or "", "title": it.get("title") or "", "type": it.get("type") or "",
            "equipment": list(it.get("equipment") or []), "applicable": True, "na_reason": None,
            "safety": ev.is_safety(None, f"{it.get('title') or ''} {it.get('type') or ''}") or any(p["safety"] for p in live),
            "point_ready": bool(live) and not missing, "test": ts, "test_record": "", "evidence_status": status,
            "missing": missing, "counts": ev.counts(pts), "inputs": pts, "outputs": [], "source": "requirement_set",
            "unmatched_points": [p for p in (it.get("points") or []) if str(p).strip() not in tags
                                 and by_stag.get(str(p).strip().upper()) is None],
        })
    return out


def summary(findings: list[dict]) -> dict:
    app = [f for f in findings if f["applicable"]]
    by: dict[str, int] = {k: 0 for k in ev.STATUSES}
    for f in findings:
        by[f["evidence_status"]] += 1
    secs: dict[str, dict] = {}
    for f in app:
        s = secs.setdefault(f["sec"], {"sec": f["sec"], "name": f["sec_name"], "total": 0,
                                       **{k: 0 for k in ev.STATUSES}})
        s["total"] += 1
        s[f["evidence_status"]] += 1
    return {"total": len(findings), "applicable": len(app), "by_status": by,
            "sections": sorted(secs.values(), key=lambda x: [int(p) if p.isdigit() else 0 for p in x["sec"].split(".")])}
