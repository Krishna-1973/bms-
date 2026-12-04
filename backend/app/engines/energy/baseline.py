"""Energy baseline from bills or the manual."""
from __future__ import annotations

from typing import Any

from ...document_processing.bills import parse_bills, parse_gas, parse_water
from ...document_processing.manual import extract_energy, parse_manual
from ..jsutil import NAN, Fmt, clamp, div, isfin, jmax, jsum, num, test


def energy_source(bill_text: str, man: str, area_value: Any, F: Fmt | None = None) -> dict:
    """Bills when they parse, otherwise energy figures from the building manual."""
    b = parse_bills(bill_text or "")
    if b["rows"]:
        return {"src": "bills", "rows": b["rows"], "err": ""}
    M = parse_manual(man or "")
    E = extract_energy(man or "", M.get("area") or num(area_value), F)
    if E.get("rows"):
        return {"src": "manual", "rows": E["rows"], "err": "", "E": E}
    err = b["err"] if (bill_text or "").strip() else "No bills, and no annual kWh found in the building manual."
    return {"src": "none", "rows": [], "err": err, "E": E}


def _avg(xs: list[float]) -> float:
    return jsum(xs) / len(xs) if xs else NAN


def baseline(S: dict, M: dict, man: str, rows: list[dict], gas_text: str, water_text: str, flat_manual: bool,
             stated_annual: float | None = None) -> dict:
    """Annualised electricity, gas and water figures, tariff, load factor and intensity.

    When the electricity report states an explicit Total/year figure, prefer that over the monthly sum (Fix 13).
    """
    n = len(rows)
    scale = 12 / n if n else 0
    annual = jsum(r["kwh"] for r in rows) * scale
    if stated_annual is not None and isfin(stated_annual) and stated_annual > 0:
        annual = float(round(stated_annual))
    kva_arr = [r["kva"] if isfin(r.get("kva", NAN)) else
               (r["kw"] / (r["pf"] if isfin(r.get("pf", NAN)) else 0.95) if isfin(r.get("kw", NAN)) else NAN)
               for r in rows]
    max_kva = jmax(0, *[k for k in kva_arr if isfin(k)])
    pfs = [r["pf"] for r in rows if isfin(r.get("pf", NAN))]
    avg_pf = _avg(pfs)
    has_cost = n > 0 and all(isfin(r.get("cost", NAN)) for r in rows)
    tot_cost = jsum(r["cost"] for r in rows) * scale if has_cost else NAN
    cmin = M["contract"] * 0.75 if M.get("contract") else 0
    dem_charges = jsum(jmax(k, cmin) if isfin(k) else 0 for k in kva_arr) * S["dem"] * scale
    rate = S["rate"]
    if has_cost and annual > 0:
        r = (tot_cost - dem_charges) / annual
        if r > 0:  # approved change D1 (docs/VALIDATION.md): the original required r > 0.5, an INR-only threshold
            rate = r
    # D15: without bill/manual cost and without a user rate, cost stays unpriced (0) — never annual * 8.
    if has_cost:
        cost = tot_cost
    elif rate and rate > 0:
        cost = annual * rate + dem_charges
    else:
        cost = 0.0
        rate = 0.0

    GP = parse_gas(gas_text or "")
    gn = len(GP["rows"])
    gscale = 12 / gn if gn else 0
    gas_annual = jsum(r["kwh"] for r in GP["rows"]) * gscale
    g_has_cost = gn > 0 and all(isfin(r["cost"]) for r in GP["rows"])
    gas_cost = jsum(r["cost"] for r in GP["rows"]) * gscale if g_has_cost else gas_annual * S["gasRate"]
    gas_rate = gas_cost / gas_annual if gas_annual > 0 else 0
    gas_heat = gas_annual * S["gasHeat"]

    WP = parse_water(water_text or "")
    wn = len(WP["rows"])
    wscale = 12 / wn if wn else 0
    wat_annual = jsum(r["kl"] for r in WP["rows"]) * wscale
    w_has_cost = wn > 0 and all(isfin(r["cost"]) for r in WP["rows"])
    wat_cost = jsum(r["cost"] for r in WP["rows"]) * wscale if w_has_cost else wat_annual * S["watRate"]
    wat_rate = wat_cost / wat_annual if wat_annual > 0 else 0
    if isfin(S["towerW"]):
        tower_share = clamp(S["towerW"], 0, 100) / 100
    else:
        aircooled = M.get("has", {}).get("aircooled")
        tower_share = 0 if aircooled and not test(r"water.cooled|cooling tower", man) else 0.30
    tower_w = wat_annual * tower_share

    lfs = [r["kwh"] / (r["kw"] * 730) for r in rows if isfin(r.get("kw", NAN)) and r["kw"] > 0]
    LF = _avg(lfs)
    occ = clamp(S["hours"] / 168, 0.05, 1)
    exp_lf = occ * 0.75 + (1 - occ) * 0.15
    EUI = annual / S["area"] if S["area"] > 0 else NAN
    hvac_kwh = annual * S["hvac"]
    max_m = max(r["kwh"] for r in rows) if n else NAN
    min_m = min(r["kwh"] for r in rows) if n else NAN
    swing = NAN if flat_manual else div(max_m - min_m, max_m)
    return {
        "n": n, "scale": scale, "annual": annual, "kvaArr": kva_arr, "maxKva": max_kva, "avgPF": avg_pf,
        "hasCost": has_cost, "totCost": tot_cost, "demCharges": dem_charges, "rate": rate, "cost": cost,
        "gas": {"annual": gas_annual, "cost": gas_cost, "rate": gas_rate, "months": gn, "hasCost": g_has_cost,
                "err": GP["err"], "heat": gas_heat},
        "water": {"annual": wat_annual, "cost": wat_cost, "rate": wat_rate, "months": wn, "hasCost": w_has_cost,
                  "share": tower_share, "towerW": tower_w},
        "LF": LF, "expLF": exp_lf, "EUI": EUI, "hvacKWh": hvac_kwh, "swing": swing,
    }
