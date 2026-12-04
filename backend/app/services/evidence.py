"""Evidence classification for reports and the gap register. Nothing here changes a number the engines produced; it
labels where each input came from and what a person must do to confirm a gap.

Input classes: verified, mapped (by a person or a filled matrix), auto-mapped (point-list tag match), inferred / derived
(read from the manual, not confirmed), missing, assumed default (the engine's fallback for a blank field)."""
from __future__ import annotations

import re
from typing import Any

from ..engines.airah import load_wb

DOMAIN_DISCIPLINE = {
    "Supervisory control": "BMS controls",
    "Plant parameters": "BMS controls / Mechanical",
    "Ventilation & airflow": "BMS controls / Mechanical",
    "Variable speed drives": "Electrical / BMS controls",
    "Operations & management": "Facilities management",
}
SUB_DISCIPLINE = {"Metering & data": "Electrical (metering)", "BMS & AI integration": "BMS integration"}

# the engine's fallbacks for blank site fields (site_inputs); reported as assumptions, never as data.
# Energy rate is never assumed (D15): blank → missing / TARIFF NEEDED, never a built-in 8.
DEFAULTS = {"hours": (60, "h/week"), "bench": (160, "kWh/m²·yr"), "hvac": (55, "% of electricity"),
            "gas_heat": (80, "% of gas for heating"), "dem": (0, "per kVA·month")}
FIELD_LABEL = {"name": "Building name", "currency": "Currency", "area": "Floor area", "hours": "Occupied hours",
               "bench": "Benchmark EUI", "hvac": "HVAC share", "dem": "Demand charge", "rate": "Energy rate",
               "gas_heat": "Gas used for heating", "gas_rate": "Gas rate", "tower_w": "Cooling tower water share",
               "wat_rate": "Water rate"}


def _tag(title: str) -> str | None:
    m = re.match(r"(?:Sensor|Write point) (\S+)", title)
    return m.group(1) if m else None


def gap_discipline(g: dict, strategies: dict[int, dict], points: dict[str, dict]) -> str:
    layer, title = g.get("layer"), g.get("title", "")
    if layer == "S":
        if g.get("strat"):
            return DOMAIN_DISCIPLINE.get(strategies.get(g["strat"], {}).get("dom", ""), "BMS controls")
        if re.search(r"power factor|contract demand", title, re.I):
            return "Electrical"
        if re.search(r"intensity|benchmark", title, re.I):
            return "Energy management"
        return "BMS controls"
    if layer in ("N", "C"):
        p = points.get(_tag(title) or "")
        sub = p.get("sub") if p else None
        return SUB_DISCIPLINE.get(sub or "", f"BMS integration — {sub}" if sub else "BMS integration")
    if layer == "B":
        sub = title.split(":")[0]
        return SUB_DISCIPLINE.get(sub, f"BMS integration — {sub}")
    if layer == "D":
        return "Controls design"
    return "BMS integration"


def gap_verification(g: dict, strategies: dict[int, dict]) -> str:
    layer, title = g.get("layer"), g.get("title", "")
    tag = _tag(title)
    if layer == "S" and g.get("strat"):
        cx = strategies.get(g["strat"], {}).get("cx")
        return f"Commissioning test: {cx}" if cx else "Functional test of the strategy after the points are mapped."
    if layer == "S":
        if re.search(r"power factor", title, re.I):
            return "Check power factor correction at the main switchboard; confirm with one month of interval data."
        if re.search(r"contract demand", title, re.I):
            return "Compare 12 months of recorded maximum demand with the contracted value."
        if re.search(r"intensity|benchmark", title, re.I):
            return "Reconcile 12 months of utility bills and the floor area against the benchmark."
        return "Trend plant status against the occupancy schedule for two weeks."
    if layer == "N" and tag:
        return f"Confirm {tag} on the BMS: object reference, live value, and calibration against a reference instrument."
    if layer == "N":
        return "Point-to-point check of each mapped sensor, then mark it Verified in the register."
    if layer == "C" and tag:
        return f"Command {tag} from the BMS, observe the field device respond, and confirm hand-back when AI is disabled."
    if layer == "C":
        return "Map the missing safety / output points and witness each control loop closing."
    if layer == "B":
        return "Map the missing points of this subsystem, verify them on site, and re-run the analysis."
    if re.search(r"G36 sequence clauses", title):
        return "Map the inputs and outputs of each clause and run the G36 functional test."
    if re.search(r"set\s*point|hard-codes", title, re.I):
        return "Confirm the values on the BMS and agree the design band with the operator."
    return "Update the design (Traceability / Strategies sheets) and re-issue the matrix."


def gap_meta(R: dict, wb: dict) -> list[dict[str, str]]:
    W = load_wb(wb)
    strategies = {s["n"]: s for s in W["S"]}
    points = {p["tag"]: p for p in W["P"]}
    return [{"discipline": gap_discipline(g, strategies, points), "verification": gap_verification(g, strategies)}
            for g in R.get("gaps", [])]


def _num(v: Any) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v else None


def evidence_basis(inputs: dict, R: dict, mappings: dict[str, dict], facts: list[dict]) -> dict[str, Any]:
    """Classify the run's inputs. inputs: the run's input snapshot; mappings: {tag: {s, method, ...}} as saved after
    the run; facts: extracted manual facts with their verification status."""
    site = inputs.get("site") or {}
    user = set(site.get("user_fields") or [])
    by_field = {f["field"]: f for f in facts}
    rows: list[dict[str, str]] = []
    for k, label in FIELD_LABEL.items():
        v = site.get(k)
        present = v not in (None, "") and (_num(v) is None or _num(v) != 0 or k in ("dem",))
        if k in user and present:
            cls, note = "entered", "entered by the user"
        elif present and k in by_field:
            f = by_field[k]
            ver = f.get("verification_status")
            cls = "verified" if ver == "confirmed" else f.get("confidence", "inferred")
            note = f"from the manual{f' p.{f['page']}' if f.get('page') else ''} ({f.get('method')})" + \
                   (" — confirmed" if ver == "confirmed" else " — not yet confirmed")
        elif present:
            cls, note = "entered", "site settings"
        elif k == "rate":
            cls, note = "missing", "TARIFF NEEDED — enter the tariff or upload bills with a Cost column"
            present = False
        elif k in DEFAULTS:
            d, unit = DEFAULTS[k]
            cls, note = "assumed", f"blank — the analysis assumes {d} {unit}"
        else:
            cls, note = "missing", "not given"
        shown = v if present else (DEFAULTS[k][0] if k in DEFAULTS else None)
        rows.append({"input": label, "value": "" if shown is None else str(shown), "class": cls, "note": note})

    src = R.get("billSrc")
    if src == "bills":
        energy = {"class": "stated", "note": f"{len(R.get('rows') or [])} months of utility bills"}
    elif src == "manual":
        energy = {"class": "derived", "note": "annual figures read from the manual" + (" (spread evenly over 12 months)"
                                                                                      if R.get("flat") else "")}
    else:
        energy = {"class": "missing", "note": "no electricity bills and no usable figures in the manual"}

    cnt = {"verified": 0, "mapped": 0, "auto_mapped": 0, "auto_na": 0, "na": 0, "missing": 0}
    for m in mappings.values():
        s, method = m.get("s", 0), m.get("method", "default")
        if s == 2:
            cnt["verified"] += 1
        elif s == 1:
            cnt["auto_mapped" if method == "pointlist" else "mapped"] += 1
        elif s == 3:
            cnt["auto_na" if m.get("auto") else "na"] += 1
        else:
            cnt["missing"] += 1
    confirmed = sum(1 for f in facts if f.get("verification_status") == "confirmed")
    return {"site": rows, "energy": energy, "points": cnt, "facts": {"total": len(facts), "confirmed": confirmed,
            "rejected": sum(1 for f in facts if f.get("verification_status") == "rejected")}}
