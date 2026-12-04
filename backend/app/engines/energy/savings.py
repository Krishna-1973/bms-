"""Strategy savings: OEH maxima x realisation, combined multiplicatively and capped."""
from __future__ import annotations

from typing import Any

from ..jsutil import div, jmin, jsstr, jsum, search, test, truthy


def parse_save(save: Any) -> tuple[float, str]:
    """OEH guide maximum, e.g. '10% HVAC' -> (0.10, 'hvac')."""
    m = search(r"(\d+)\s*%\s*(.*)", jsstr(save) if save not in (None, "") else "", "")
    if not m:
        return 0.0, ""
    return int(m.group(1)) / 100, m.group(2).lower()


def strategy_energy(s: dict, base: dict, mgmt: bool, saving_applies: bool) -> tuple[float, float, float]:
    """Uncombined electricity kWh, gas kWh and water kL a strategy could save."""
    p, b = parse_save(s.get("save"))
    H = base["hvacKWh"]
    if test(r"overall|hvac", b, ""):
        bk = H
    elif test(r"chiller|compressor|cooling", b, ""):
        bk = H * 0.55
    elif test(r"pre-?treat", b, ""):
        bk = H * 0.55 * 0.25
    elif test(r"condenser fan", b, ""):
        bk = H * 0.04
    elif test(r"cw pump", b, ""):
        bk = H * 0.05
    elif test(r"pump", b, ""):
        bk = H * 0.08
    elif test(r"ventilation", b, ""):
        bk = H * 0.11
    elif test(r"fan", b, ""):
        bk = base["annual"] * 0.03 if test(r"carpark|co\b", s.get("name") or "", "i") else H * 0.22
    elif test(r"boiler", b, ""):
        bk = 0
    else:
        bk = H * 0.1
    real = 0.08 if mgmt else 0.35
    kwh = p * bk * real if saving_applies else 0
    gas_heat = base["gas"]["heat"]
    gb = gas_heat if test(r"overall|hvac|boiler|heat", b, "") else gas_heat * 0.3 if test(r"ventilation", b, "") else 0
    gkwh = p * gb * real if saving_applies else 0
    tw = base["water"]["towerW"]
    if test(r"chiller|compressor|cooling|pre-?treat|cw pump", b, ""):
        wb = tw * (0.25 if test(r"pre-?treat", b, "") else 1)
    elif test(r"overall|hvac", b, ""):
        wb = tw
    else:
        wb = 0
    wkl = p * wb * real if saving_applies else 0
    return kwh, gkwh, wkl


def _combined(total: float, parts: list[float]) -> float:
    prod = 1.0
    for x in parts:
        r = div(x, total)
        r = r if truthy(r) else 0
        prod *= 1 - jmin(0.9, r)
    return total * (1 - prod)


def combine_savings(strat: list[dict], base: dict) -> dict:
    """Combine non-cumulative savings multiplicatively, cap them, and price each strategy."""
    annual, gas_annual, wat_annual = base["annual"], base["gas"]["annual"], base["water"]["annual"]
    raw = jsum(s["kwh"] for s in strat)
    comb = jmin(_combined(annual, [s["kwh"] for s in strat]), annual * 0.30)
    f = comb / raw if truthy(raw) else 0
    graw = jsum(s["gkwh"] for s in strat)
    gcomb = jmin(_combined(gas_annual, [s["gkwh"] for s in strat]), gas_annual * 0.30)
    gf = gcomb / graw if truthy(graw) else 0
    wraw = jsum(s["wkl"] for s in strat)
    wcomb = jmin(_combined(wat_annual, [s["wkl"] for s in strat]), base["water"]["towerW"] * 0.4)
    wf = wcomb / wraw if truthy(wraw) else 0
    for s in strat:
        s["kwh"] *= f
        s["gkwh"] *= gf
        s["wkl"] *= wf
        s["ecost"] = s["kwh"] * base["rate"]
        s["gcost"] = s["gkwh"] * base["gas"]["rate"]
        s["wcost"] = s["wkl"] * base["water"]["rate"]
        s["cost"] = s["ecost"] + s["gcost"] + s["wcost"]
    return {"raw": raw}
