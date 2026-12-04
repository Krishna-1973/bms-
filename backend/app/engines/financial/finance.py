"""Phased investment, cash flow, NPV, IRR, payback and carbon (port of finance())."""
from __future__ import annotations

from .. import reference as ref
from ..jsutil import NAN, clamp, isfin, jmax, jmin, jsround, jsstr, jsum, num, or_


def assumptions(settings: dict | None) -> dict:
    """The A object: finance form values with the original defaults; no-capex zeroes the capital items."""
    s = {**ref.FINANCE_DEFAULTS, **(settings or {})}

    def v(k: str, d: float) -> float:
        x = num(s.get(k))
        return x if isfin(x) else d

    nc = bool(s.get("no_capex"))
    return {"gasCo2": v("gas_co2", 0.183), "noCap": nc, "pt": 0 if nc else v("pt", 0), "cx": 0 if nc else v("cx", 0),
            "plat": v("plat", 0), "tar": 0 if nc else v("tar", 0), "esc": v("esc", 0) / 100, "disc": v("disc", 0) / 100,
            # approved change D2 (docs/VALIDATION.md): a blank grid factor used 0.71 in the original, not the form's 0.208
            "yrs": int(clamp(jsround(v("yrs", 10)), 1, 25)), "grid": v("grid", 0.208)}


def _npv_at(cf: list[float], r: float) -> float:
    return jsum(c / (1 + r) ** i for i, c in enumerate(cf))


def finance(R: dict, A: dict) -> dict:
    rows = R["rows"]
    n = len(rows)
    scale = 12 / n if n else 0
    S = R["S"]
    cmin = R["M"]["contract"] * 0.75 if R["M"].get("contract") else 0
    mon = []
    for r in rows:
        kw, pf = r.get("kw", NAN), r.get("pf", NAN)
        kva = r["kva"] if isfin(r.get("kva", NAN)) else (kw / (pf if isfin(pf) else 0.95) if isfin(kw) else NAN)
        billed = jmax(kva, cmin) if isfin(kva) else NAN
        dem = billed * S["dem"] if isfin(billed) else 0
        en = r["kwh"] * R["rate"]
        tot = r["cost"] if isfin(r.get("cost", NAN)) else en + dem
        lf = r["kwh"] / (kw * 730) if isfin(kw) and kw > 0 else NAN
        mon.append({**r, "kva": kva, "billed": billed, "dem": dem, "en": jmin(en, tot), "other": jmax(0, tot - en - dem), "tot": tot,
                    "lf": lf, "eui": r["kwh"] / S["area"] if S["area"] > 0 else NAN, "blend": tot / r["kwh"]})

    def total(k: str) -> float:
        return jsum(m[k] if isfin(m[k]) else 0 for m in mon) * scale

    split = {"en": total("en"), "dem": total("dem"), "other": total("other")}
    strat = R["strat"]
    by_n = {s["n"]: s for s in strat}
    strat_k = jsum(s["kwh"] for s in strat)
    proj_annual = R["annual"] - strat_k
    proj_eui = proj_annual / S["area"] if S["area"] > 0 else NAN
    H = R["hvacKWh"]
    EU = [{"nm": nm, "kwh": H * f} for nm, f in (("Chillers / compressors", .55), ("AHU & fan systems", .22),
                                                  ("Pumps (CHW, CW, HHW)", .13), ("Cooling-tower fans", .04), ("Other HVAC", .06))]
    EU.append({"nm": "Non-HVAC (lighting, plug, lifts)", "kwh": jmax(0, R["annual"] - H), "non": True})

    # investment by phase: each missing point is costed once, in the first phase that needs it
    seen: set[str] = set()
    safe_miss = [x["tag"] for x in R["safe"] if x["s"] == 0]
    seen.update(safe_miss)
    phases: list[dict] = []
    if safe_miss:
        phases.append({"ph": "0 - G36 safety & alarm points" if R["basis"] == "G36" else "0 - AI safety enablers", "list": [],
                       "pts": len(safe_miss), "kwh": 0, "sav": 0, "capex": len(safe_miss) * A["pt"]})
    # Active / unverified strategies belong only in the Check roadmap row (Fix 14), not valued phases.
    val_s = [by_n[x] for x in R["appS"]
             if (by_n[x]["kwh"] > 0 or by_n[x]["cost"] > 0)
             and by_n[x].get("status") not in ("active", "unverified")]
    val_s.sort(key=lambda s: (jsstr(s.get("phase")).casefold(), s["n"]))
    for s in val_s:
        ph = jsstr(or_(s.get("phase"), "Unphased"))
        P = next((x for x in phases if x["ph"] == ph), None)
        if P is None:
            P = {"ph": ph, "list": [], "pts": 0, "kwh": 0, "sav": 0, "capex": 0}
            phases.append(P)
        nw = [t for t in s["miss"] if t not in seen]
        seen.update(nw)
        P["list"].append(s["n"])
        P["pts"] += len(nw)
        P["kwh"] += s["kwh"]
        P["sav"] += s["cost"]
        P["capex"] += len(nw) * A["pt"] + A["cx"]
    tg = [g for g in R["gaps"] if g.get("kind") and (g.get("cost") or 0) > 0]
    if tg:
        phases.append({"ph": "Tariff & power quality", "list": [], "items": [g["title"] for g in tg], "pts": 0, "kwh": 0,
                       "sav": jsum(g["cost"] for g in tg), "capex": A["tar"] if any(g["kind"] == "pf" for g in tg) else 0})
    for P in phases:
        P["pay"] = P["capex"] / P["sav"] if P["sav"] > 0 else NAN
    capex = jsum(P["capex"] for P in phases)
    sav = jsum(P["sav"] for P in phases)
    area = S["area"] if isfin(S["area"]) and S["area"] else 0
    opex = A["plat"] * area
    net = sav - opex
    # cash flow: year 1 at 60% while phases roll out, then full; savings escalate with tariff, platform fee flat
    cf = [-capex]
    for y in range(1, A["yrs"] + 1):
        ramp = 0.6 if y == 1 else 1
        cf.append(sav * ramp * (1 + A["esc"]) ** (y - 1) - opex)
    npv = _npv_at(cf, A["disc"])
    irr = NAN
    if capex > 0 and _npv_at(cf, -0.99 + 1e-9) > 0 and _npv_at(cf, 5) < 0:
        lo, hi = -0.99, 5.0
        for _ in range(80):
            m = (lo + hi) / 2
            if _npv_at(cf, m) > 0:
                lo = m
            else:
                hi = m
        irr = (lo + hi) / 2
    cum: list[float] = []
    acc = 0.0
    for c in cf:
        acc += c
        cum.append(acc)
    pay_yr = NAN
    for i in range(1, len(cum)):
        if cum[i] >= 0 and cum[i - 1] < 0:
            pay_yr = i - 1 + (-cum[i - 1]) / (cum[i] - cum[i - 1])
            break
    if capex == 0 and net > 0:
        pay_yr = 0
    simple = capex / net if net > 0 else NAN
    strat_g = R.get("totG") or 0
    co2 = (R["annual"] * A["grid"] + R["gas"]["annual"] * A["gasCo2"]) / 1000
    co2_sav = (strat_k * A["grid"] + strat_g * A["gasCo2"]) / 1000
    proj = [{**m, "pk": m["kwh"] * (1 - strat_k / R["annual"]) if R["annual"] > 0 else m["kwh"]} for m in mon]
    return {"A": A, "mon": mon, "proj": proj, "split": split, "stratK": strat_k, "stratG": strat_g, "projAnnual": proj_annual,
            "projEUI": proj_eui, "EU": EU, "phases": phases, "capex": capex, "sav": sav, "opex": opex, "net": net, "cf": cf,
            "cum": cum, "npv": npv, "irr": irr, "payYr": pay_yr, "simple": simple, "co2": co2, "co2Sav": co2_sav,
            "life": cum[-1] + capex, "ptsTotal": len(seen)}
