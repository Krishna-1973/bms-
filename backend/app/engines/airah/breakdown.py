"""Per-strategy evidence breakdown for the 20 OEH strategies (both bases). Reads the engine's strategy results; it does
not recompute readiness, status or savings."""
from __future__ import annotations

from .. import evidence_status as ev
from .catalogue import load_wb

DOC_FIELDS = (("guard", "Guard-rails"), ("fb", "Fallback"), ("kpi", "KPI"), ("cx", "Commissioning test"))


def strategy_breakdown(R: dict, wb: dict, st: dict[str, dict], methods: dict[str, str],
                       conflicts: dict[int, list[str]] | None = None) -> list[dict]:
    """R: engine results; st: statuses after the run; methods: {tag: mapping method};
    conflicts: {strategy n: [conflict ids]} from services.conflicts."""
    W = load_wb(wb)
    conflicts = conflicts or {}
    out: list[dict] = []
    for s in R.get("strat", []):
        n = s["n"]
        links = W["linksByS"].get(n, [])
        pts = [ev.point_record(l["tag"], st.get(l["tag"]), methods.get(l["tag"]), W["byTag"].get(l["tag"]), l["role"],
                               l["rw"]) for l in links]
        reads = [p for p in pts if "R" in (p["rw"] or "")]
        writes = [p for p in pts if "W" in (p["rw"] or "")]
        mf = s.get("mf") or {}
        applicable = bool(s.get("app")) and s.get("status") not in ("out", "na")
        status = ev.aggregate([p["status"] for p in pts], applicable=applicable, conflicting=bool(conflicts.get(n)),
                              documentary=mf.get("state") == "yes")
        docs = {k: {"label": lab, "present": bool(str(s.get(k) or "").strip()), "text": str(s.get(k) or "").strip()}
                for k, lab in DOC_FIELDS}
        out.append({
            "n": n, "name": s.get("name"), "domain": s.get("dom"), "phase": s.get("phase"),
            "engine_status": s.get("status"), "readiness": s.get("rd"), "evidence_status": status,
            "applicable": applicable, "kwh": s.get("kwh"), "gas_kwh": s.get("gkwh"), "water_kl": s.get("wkl"),
            "annual_value": s.get("cost"),
            "counts": ev.counts(pts),
            "read": {"total": len(reads), **_rw(reads)}, "write": {"total": len(writes), **_rw(writes)},
            "missing_read": [p["tag"] for p in reads if p["status"] == ev.MISSING],
            "missing_write": [p["tag"] for p in writes if p["status"] == ev.MISSING],
            "missing_roles": list(s.get("missingRoles") or []),
            "safety_missing": [p["tag"] for p in pts if p["safety"] and p["status"] == ev.MISSING],
            "documentation": docs, "documentation_missing": [d["label"] for d in docs.values() if not d["present"]],
            "manual": {"state": mf.get("state") or "absent", "quote": mf.get("quote") or ""},
            "feedback_mapped": bool(s.get("fbMapped")), "outputs_mapped": bool(s.get("outsMapped")),
            "conflicts": list(conflicts.get(n, [])),
            "points": pts,
        })
    return out


def _rw(pts: list[dict]) -> dict[str, int]:
    return {"verified": sum(1 for p in pts if p["status"] == ev.VERIFIED),
            "mapped_unverified": sum(1 for p in pts if p["status"] == ev.MAPPED_UNVERIFIED),
            "auto_mapped": sum(1 for p in pts if p["auto_mapped"]),
            "missing": sum(1 for p in pts if p["status"] == ev.MISSING),
            "na": sum(1 for p in pts if p["status"] == ev.NOT_APPLICABLE)}
