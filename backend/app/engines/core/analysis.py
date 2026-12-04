"""Points-traceability analysis (port of analyse()): strategy readiness, the five effectiveness layers, gaps
and correlations. Works on the AIRAH DA28 matrix, or on the G36 workbook built by engines.ashrae_g36."""
from __future__ import annotations

import math
import re
from datetime import datetime

from ...document_processing.constraints import manual_constraints
from ...document_processing.manual import parse_manual, schedule_text, setpoint_text
from .. import energy as en
from .. import reference as ref
from ..airah.catalogue import _uniq, load_wb
from ..ashrae_g36.catalogue import g36_equip
from ..ashrae_g36.clauses import g36_clauses
from ..jsutil import NAN, Fmt, clamp, isfin, jmax, jsround, jsstr, jsum, num, test, truthy
from ..patterns import FEAT, G36X
from .features import auto_na, feature

ROLEW, STV, STNAME, STATUS, ACH = ref.ROLEW, ref.STV, ref.STNAME, ref.STATUS, ref.ACH


def site_inputs(site: dict) -> dict:
    """The S object analyse() built from the site settings form."""
    def n(k):
        return num(site.get(k))
    area, hours = n("area"), n("hours")
    gh = n("gas_heat")
    return {
        "name": site.get("name") or "Building",
        "area": area if area > 0 else NAN,
        "hours": hours if hours > 0 else 60,
        "hoursSet": hours > 0,
        "bench": n("bench") if truthy(n("bench")) else 160,
        "hvac": (n("hvac") if truthy(n("hvac")) else 55) / 100,
        "dem": n("dem") if truthy(n("dem")) else 0,
        "rate": n("rate") if truthy(n("rate")) else 0,
        "gasHeat": (gh if isfin(gh) else 80) / 100,
        "gasRate": n("gas_rate") if truthy(n("gas_rate")) else 0,
        "towerW": n("tower_w"),
        "watRate": n("wat_rate") if truthy(n("wat_rate")) else 0,
    }


def analyse(inp: dict) -> dict:
    """Run the analysis.

    inp: basis, wb (raw workbook), st (statuses, updated in place by auto N/A), cst (G36 clause statuses),
    site (site settings incl. currency and user_fields), texts {bills, gas, water, manual}, ts (datetime).
    """
    basis = inp["basis"]
    G3 = basis == "G36"
    B = ref.BASES[basis]
    W = load_wb(inp["wb"])
    ST: dict[str, dict] = inp["st"]
    for p in W["P"]:
        ST.setdefault(p["tag"], {"s": 0, "ref": "", "user": False})
    site = inp["site"]
    F = Fmt(site.get("currency") or "£|en-GB")
    fmt, pct = F.fmt, F.pct
    texts = inp["texts"]
    man = texts.get("manual") or ""
    S = site_inputs(site)
    M = parse_manual(man)
    auto_na(W, ST, M, man, basis)

    def val(t):
        return STV[ST[t]["s"] if t in ST else 0]

    def vpos(t) -> bool:
        v = val(t)
        return v is not None and v > 0

    def vzero(t) -> bool:
        return val(t) == 0

    def vnum(t) -> float:
        return val(t) or 0

    def is_na(t) -> bool:
        return t in ST and ST[t]["s"] == 3

    ES = en.energy_source(texts.get("bills") or "", man, site.get("area"), F)
    rows, err, bill_src, EX = ES["rows"], ES["err"], ES["src"], ES.get("E")
    if bill_src == "manual" and EX and EX.get("hvac") and "hvac" not in set(site.get("user_fields") or []):
        S["hvac"] = EX["hvac"] / 100
    from ...document_processing.energy_report import energy_report_facts
    stated_annual = inp.get("stated_annual_kwh") or energy_report_facts(texts.get("bills") or "").get("annual_kwh")
    base = en.baseline(S, M, man, rows, texts.get("gas") or "", texts.get("water") or "",
                       bill_src == "manual" and bool(EX) and bool(EX.get("flat")),
                       stated_annual=stated_annual)
    n, scale, annual = base["n"], base["scale"], base["annual"]
    max_kva, avg_pf, rate, cost = base["maxKva"], base["avgPF"], base["rate"], base["cost"]
    LF, exp_lf, EUI, hvac_kwh, swing = base["LF"], base["expLF"], base["EUI"], base["hvacKWh"], base["swing"]

    # strategies
    m_cons = manual_constraints(man)
    blocked_strats = {n for c in m_cons if c.get("key") == "chw_setpoint" for n in c.get("strategies", [])}
    strat: list[dict] = []
    for s in W["S"]:
        if s["n"] in blocked_strats and test(r"^1\s*-", jsstr(s.get("phase")), ""):
            s = {**s, "phase": "3 - Mechanical"}
        links = W["linksByS"].get(s["n"], [])
        roles = _uniq(l["role"] for l in links)
        mgmt = test(r"^4", jsstr(s.get("phase")), "") or test(r"operations", s.get("dom") or "")
        out_scope = G3 and not G36X.get(s["n"])
        req = (["Input"] if mgmt else ["Input", "Output", "Feedback"]) if G3 else (ref.REQ_MGMT if mgmt else ref.REQ_CTRL)
        missing_roles = [r for r in req if r not in roles]
        doc_missing = [lab for k, lab in (("guard", "guard-rails"), ("fb", "fallback"), ("kpi", "KPI"), ("cx", "commissioning test"))
                       if not jsstr(s.get(k) or "").strip()]
        outs = [l for l in links if l["role"] == "Output"]
        app = not out_scope and not (outs and all(is_na(l["tag"]) for l in outs))
        live = [l for l in links if not is_na(l["tag"])]
        wsum = vsum = 0.0
        for l in live:
            w = ROLEW.get(l["role"]) or 0.7
            wsum += w
            vsum += w * vnum(l["tag"])
        rd = vsum / wsum if wsum else 0
        miss = _uniq(l["tag"] for l in live if vzero(l["tag"]))
        fb_mapped = any(l["role"] == "Feedback" and vpos(l["tag"]) for l in live)
        live_outs = [l for l in outs if not is_na(l["tag"])]
        if G3:
            outs_mapped = (jsum(1 for l in live_outs if vpos(l["tag"])) / len(live_outs) >= 0.8) if live_outs else True
        else:
            outs_mapped = all(vpos(l["tag"]) for l in live_outs)
        man_pages = inp.get("_manual_pages")
        mf = feature(man, FEAT.get(s["n"]), man_pages if isinstance(man_pages, list) else None)
        if out_scope:
            status = "out"
        elif not app:
            status = "na"
        elif mf["state"] == "yes":
            q = mf.get("quote") or ""
            # #1 still scans the whole manual for an optimum-stop clause (start/stop pair).
            if s["n"] == 1 and not test(r"optimum\s+stop|optimal\s+stop", man):
                status = "partial"
                mf = {**mf, "state": "partial", "reason": "start only — no optimum stop"}
            # #3 partial rules inspect only the matched SAT clause, never unrelated supply-air text (Fix 6).
            elif s["n"] == 3 and (
                test(r"high select|overr?id(?:e|ing)|graphic", q)
                or test(r"^Figure\s+\d", q)
            ):
                status = "partial"
                mf = {**mf, "state": "partial", "reason": "figure / override only — not a full SAT reset"}
            else:
                status = "active" if rd >= 0.7 else "unverified"
        else:
            status = "ready" if rd >= 0.7 else "partial" if rd >= 0.45 else "blocked"
        applies = app and status not in ("active", "unverified")
        kwh, gkwh, wkl = en.strategy_energy(s, base, mgmt, applies)
        strat.append({**s, "roles": roles, "mgmt": mgmt, "req": list(req), "missingRoles": missing_roles,
                      "docMissing": doc_missing, "app": app, "rd": rd, "miss": miss, "fbMapped": fb_mapped,
                      "outsMapped": outs_mapped, "mf": mf, "status": status, "kwh": kwh, "gkwh": gkwh, "wkl": wkl,
                      "cost": 0})
    combo = en.combine_savings(strat, base)
    SB = {s["n"]: s for s in strat}
    appS = [s for s in strat if s["app"]]
    gaps: list[dict] = []

    def G(o: dict) -> None:
        gaps.append({"kwh": 0, "cost": 0, "unlock": 0, **o})

    def unlock_for(tag: str) -> dict:
        ss = [SB[n] for n in _uniq(l["s"] for l in W["linksByTag"].get(tag, []))]
        ss = [s for s in ss if s and s["app"] and s["status"] != "active"]
        return {"list": [s["n"] for s in ss], "value": jsum(s["cost"] for s in ss)}

    def pt_lab(t: str) -> str:
        p = W["byTag"].get(t)
        return f"{t} ({p['stag']})" if p and p.get("stag") else t

    # DESIGN
    nA = len(appS) or 1
    role_comp = jsum((len(s["req"]) - len(s["missingRoles"])) / len(s["req"]) for s in appS) / nA
    doc_comp = jsum((4 - len(s["docMissing"])) / 4 for s in appS) / nA
    conf = W["C"] or []
    conf_defined = jsum(1 for c in conf if jsstr(c.get("rule") or "").strip())
    conf_f = (conf_defined / len(conf)) * 0.7 if conf else 1
    ctrl_app = [s for s in appS if not s["mgmt"]]
    contradict = [s for s in ctrl_app if s["mf"]["state"] == "no"]
    align = 1 - len(contradict) / len(ctrl_app) if ctrl_app else 1
    g36 = g36_clauses(g36_equip(man), ST, inp.get("cst")) if G3 else None
    clause_ready = g36["ready"] / g36["tot"] if g36 and g36["tot"] else 0
    if g36:
        d_score = jsround(100 * (0.3 * role_comp + 0.15 * doc_comp + 0.15 * conf_f + 0.25 * align + 0.15 * clause_ready))
    else:
        d_score = jsround(100 * (0.4 * role_comp + 0.15 * doc_comp + 0.15 * conf_f + 0.3 * align))
    if g36 and g36["tot"] and clause_ready < 0.9:
        worst = sorted([x for x in g36["secs"] if x["tot"]], key=lambda x: x["ready"] / x["tot"])[:3]
        miss_all: dict[str, int] = {}
        for x in g36["secs"]:
            for t, c in x["miss"].items():
                miss_all[t] = miss_all.get(t, 0) + c
        top_miss = [t for t, _ in sorted(miss_all.items(), key=lambda kv: -kv[1])[:5]]
        G({"layer": "D", "title": f"{g36['tot'] - g36['ready']} of {g36['tot']} applicable G36 sequence clauses are not point-ready",
           "standard": "ASHRAE G36-2021 §5: every clause needs its §4 input and output points",
           "observed": "Weakest: " + "; ".join(f"{x['sec']} {x['name']} ({x['ready']}/{x['tot']})" for x in worst),
           "evidence": ["G36 Traceability_Matrix", "Point_Mapping", "Manual (equipment)"],
           "action": f"Map {', '.join(pt_lab(t) for t in top_miss)} first — they block the most clauses.",
           "priority": "High" if clause_ready < 0.6 else "Medium"})
    for s in appS:
        if not s["missingRoles"]:
            continue
        crit = [r for r in s["missingRoles"] if r != "Input"]
        mr = s["missingRoles"]
        if G3:
            std = "Each G36-traced strategy needs input, output and feedback points from its §5 clauses"
        elif s["mgmt"]:
            std = "Management strategies need a trigger and an M&V measure (OEH strategy 17–20; ASHRAE G14)"
        else:
            std = "Each control strategy needs trigger, input, constraint, output, feedback, safety and M&V links"
        if "M&V" in mr:
            action = f"Add an M&V point (sub-meter kW/kWh or KPI register) so {s['name'].lower()} savings can be proven."
        elif "Trigger" in mr:
            action = "Define the trigger point that decides when the strategy acts."
        else:
            action = f"Add {', '.join(mr).lower()} link(s) to the strategy design."
        G({"layer": "D", "title": f"#{s['n']} {s['name']}: design missing {', '.join(mr)} point{'s' if len(mr) > 1 else ''}",
           "standard": std, "observed": f"Traceability links present: {', '.join(s['roles']) or 'none'}",
           "evidence": ["G36 clause trace" if G3 else "Traceability sheet"], "action": action,
           "priority": "Medium" if crit else "Low"})
    if conf:
        G({"layer": "D", "title": f"{len(conf)} points written by more than one strategy",
           "standard": "Single owner or explicit priority per write point (BACnet priority 13 for AI, below operator 8)",
           "observed": f"{', '.join(jsstr(c['tag']) for c in conf)}; arbitration rules "
                       + ("defined in matrix" if conf_defined == len(conf) else f"missing for {len(conf) - conf_defined}"),
           "evidence": ["G36 output owners" if G3 else "Write Conflicts sheet"],
           "action": "Implement each arbitration rule in the AI dispatcher and BMS, then witness-test mode changes (e.g. night purge releasing before OSS start).",
           "priority": "High"})
    if contradict:
        G({"layer": "D", "title": f"Site manual hard-codes {len(contradict)} value{'s' if len(contradict) != 1 else ''} the optimisation design expects to reset",
           "standard": B["resetStd"], "observed": "; ".join(f"#{s['n']} {s['name']}" for s in contradict),
           "evidence": ["Manual", "G36 §5 sequences"] if G3 else ["Manual", "Strategies sheet"],
           "action": "Update the building user manual and sequence of operation so fixed setpoints are reset by the G36 §5 trim & respond logic within its limits."
           if G3 else "Update the building user manual and BMS functional description so fixed setpoints become AI-writable within the matrix guard-rails.",
           "priority": "High"})
    zsp, dbd = M.get("zoneSP", NAN), M.get("deadband")
    if isfin(zsp) and (zsp < 22 or (dbd is not None and dbd < 2)):
        db_t = f" with {jsstr(dbd)} °C deadband" if dbd is not None else ""
        G({"layer": "D", "title": f"Zone setpoint {jsstr(zsp)} °C{db_t} conflicts with design band", "standard": B["zoneStd"],
           "observed": f"Manual: {jsstr(zsp)} °C fixed" + (f", deadband {jsstr(dbd)} °C" if dbd is not None else ""),
           "evidence": ["Manual", "G36 §5.3"] if G3 else ["Manual", "Strategies sheet"],
           "action": "Adopt G36 §5.3 occupied heating / cooling setpoints with unoccupied setback and setup; let the zone setpoint be reset by sequence."
           if G3 else "Adopt the 22–24 °C adaptive band with after-hours setback; release ZN-CSP for AI writes.",
           "priority": "High"})

    # SYSTEM
    dom_score: dict[str, float] = {}
    doms = ref.DOMAINS + [d for d in _uniq(s["dom"] for s in W["S"]) if d not in ref.DOMAINS]

    def sw(s):
        m = re.search(r"(\d+)", jsstr(s.get("save") or ""))
        return int(m.group(1)) if m else 10

    for d in doms:
        ss = [s for s in appS if s["dom"] == d]
        if not ss:
            continue
        den = jsum(sw(s) for s in ss)
        dom_score[d] = jsum(sw(s) * ACH.get(s["status"], 0) for s in ss) / den if den else NAN
    dom_avg = jsum(dom_score.values()) / (len(dom_score) or 1)
    eui_s = clamp(100 - jmax(0, EUI / S["bench"] - 1) * 110, 10, 100) if isfin(EUI) else 50
    lf_s = clamp(100 - jmax(0, LF - exp_lf) * 450, 10, 100) if isfin(LF) else 60
    s_score = jsround(60 * dom_avg + 0.4 * (eui_s + lf_s) / 2)
    for s in appS:
        if s["status"] == "active":
            continue
        if G3:
            std = f"G36 §{', §'.join((G36X.get(s['n']) or {'sec': []})['sec'])} sequence for OEH #{s['n']} ({s['dom']}); guide max {jsstr(s.get('save'))}"
        else:
            std = f"OEH strategy #{s['n']} ({s['dom']}); guide max {jsstr(s.get('save'))}"
        mfs = s["mf"]["state"]
        q = (s["mf"].get("quote") or "").strip()
        pg = s["mf"].get("page")
        pg_s = f", p.{pg}" if pg else ""
        if mfs in ("yes", "partial", "no") and q and q != "not found":
            kind = "partial" if mfs == "partial" or (s["status"] == "partial" and mfs == "yes") else (
                "fixed" if mfs == "no" else "described")
            obs = f"Manual ({kind}{pg_s}): “{q[:120]}”"
        else:
            obs = "not found" if not q or q == "not found" else "Not described in manual"
        obs = obs + f" · point readiness {pct(s['rd'])}"
        act = jsstr(s.get("act") or "")
        if s["status"] == "ready":
            action = f"Enable: {act}. {jsstr(s.get('cx') or '')}"
        elif s["status"] == "unverified":
            action = f"Map and verify {', '.join(s['miss'][:5])} to prove the sequence runs."
        else:
            more = f" +{len(s['miss']) - 6}" if len(s["miss"]) > 6 else ""
            action = f"Map {', '.join(s['miss'][:6])}{more}, then enable {act.lower()}."
        G({"layer": "S", "strat": s["n"], "title": f"#{s['n']} {s['name']} — {STATUS[s['status']].lower()}", "standard": std,
           "observed": obs,
           "evidence": ["Manual", "G36 clause trace" if G3 else "Traceability",
                        f"Missing {len(s['miss'])} point(s)" if s["miss"] else "Points available"],
           "action": action, "kwh": s["kwh"], "gkwh": s["gkwh"], "wkl": s["wkl"], "cost": s["cost"],
           "priority": "High" if s["status"] == "ready" or s["cost"] > cost * 0.02 else "Low" if s["status"] == "unverified" else "Medium",
           "phase": s.get("phase")})
    if isfin(EUI) and EUI > S["bench"] * 1.05:
        G({"layer": "S", "title": "Energy use intensity above benchmark", "standard": f"Benchmark {fmt(S['bench'])} kWh/m²·yr",
           "observed": f"{fmt(EUI)} kWh/m²·yr ({fmt((EUI / S['bench'] - 1) * 100)}% above)", "evidence": ["Bills", "Manual (area)"],
           "action": "Headline outcome gap; the strategy gaps above close part of it.", "priority": "High", "note": "headline"})
    if isfin(LF) and LF - exp_lf > 0.03:
        G({"layer": "S", "title": "Plant running outside occupied hours",
           "standard": f"Expected load factor ≈ {fmt(exp_lf, 2)} for {fmt(S['hours'])} h/week", "observed": f"Average load factor {fmt(LF, 2)}",
           "evidence": ["Bills", "Manual (hours)"],
           "action": "Covered by G36 §5.4 / §5.15 scheduling, warm-up and setback; check 24/7 loads and after-hours overrides."
           if G3 else "Covered by #1 OSS and #2 setback; check 24/7 loads and after-hours overrides.",
           "priority": "High", "note": "see G36 §5.4" if G3 else "see #1, #2"})
    if isfin(avg_pf) and avg_pf < 0.97 and S["dem"] > 0:
        sv = jsum(jmax(0, r["kw"] / r["pf"] - r["kw"] / 0.99) if isfin(r.get("kw", NAN)) and isfin(r.get("pf", NAN)) else 0 for r in rows)
        sv *= S["dem"] * scale * (0.3 if M.get("contract") and max_kva < M["contract"] * 0.75 else 1)
        G({"layer": "S", "title": "Power factor below 0.97", "standard": "Target 0.98–0.99", "observed": f"Average PF {fmt(avg_pf, 2)}",
           "kind": "pf", "evidence": ["Bills"], "action": "Service APFC panels; target 0.99.", "cost": sv,
           "priority": "High" if avg_pf < 0.95 else "Medium"})
    if M.get("contract") and max_kva > 0 and max_kva < M["contract"] * 0.8:
        sv = jmax(0, M["contract"] * 0.75 - max_kva * 1.1 * 0.75) * S["dem"] * 12
        G({"layer": "S", "title": "Contract demand set too high", "standard": "Contract ≈ 1.1 × recorded maximum",
           "observed": f"Contract {fmt(M['contract'])} kVA vs max {fmt(max_kva)} kVA", "kind": "cd", "evidence": ["Manual", "Bills"],
           "action": f"Reduce contract demand to about {fmt(math.ceil(max_kva * 1.1 / 50) * 50)} kVA.", "cost": sv, "priority": "High"})

    # SUBSYSTEM
    subs: dict[str, dict] = {}
    for p in W["P"]:
        g = subs.setdefault(p["sub"], {"name": p["sub"], "n": 0, "na": 0, "map": 0, "ver": 0, "w": 0, "v": 0, "missing": []})
        g["n"] += 1
        s = ST[p["tag"]]["s"]
        if s == 3:
            g["na"] += 1
            continue
        w = max(1, p["uses"])
        g["w"] += w
        g["v"] += w * STV[s]
        if s >= 1:
            g["map"] += 1
        if s == 2:
            g["ver"] += 1
        if s == 0:
            g["missing"].append(p)
    sub_arr = sorted(({**g, "cov": g["v"] / g["w"] if g["w"] else None} for g in subs.values()),
                     key=lambda g: g["cov"] if g["cov"] is not None else 2)
    sub_live = [g for g in sub_arr if g["cov"] is not None]
    b_score = jsround(100 * jsum(g["cov"] * g["w"] for g in sub_live) / (jsum(g["w"] for g in sub_live) or 1))
    for g in sub_live:
        if g["cov"] >= 0.7:
            continue
        top = sorted(g["missing"], key=lambda p: -p["uses"])
        ul: dict[int, None] = {}
        for p in top:
            for x in unlock_for(p["tag"])["list"]:
                ul[x] = None
        G({"layer": "B", "title": f"{g['name']}: {pct(g['cov'])} weighted coverage", "standard": B["pointStd"],
           "observed": f"{len(g['missing'])} of {g['n'] - g['na']} points not mapped; top: {', '.join(p['tag'] for p in top[:5])}",
           "evidence": ["Points register"], "action": f"Map {', '.join(p['tag'] for p in top[:4])} first (used by most strategies).",
           "priority": "High" if g["cov"] < 0.5 else "Medium",
           "unlock": jsum(SB[n]["cost"] if n in SB else 0 for n in ul), "unlockList": list(ul)})

    # SENSOR
    r_pts = [p for p in W["P"] if "R" in str(p["dir"]) and ST[p["tag"]]["s"] != 3]
    swt = svt = 0.0
    for l in W["L"]:
        if "R" in str(l["rw"]) and not is_na(l["tag"]) and l["s"] in SB and SB[l["s"]]["app"]:
            w = ROLEW.get(l["role"]) or 0.7
            swt += w
            svt += w * vnum(l["tag"])
    sen_cov = svt / swt if swt else 0
    sen_mapped = jsum(1 for p in r_pts if ST[p["tag"]]["s"] >= 1)
    sen_ver = jsum(1 for p in r_pts if ST[p["tag"]]["s"] == 2)
    n_score = jsround(100 * (0.7 * sen_cov + 0.3 * (sen_ver / len(r_pts) if r_pts else 0)))
    miss_sen = []
    for p in r_pts:
        if ST[p["tag"]]["s"] != 0:
            continue
        miss_sen.append({"p": p, "u": unlock_for(p["tag"]), "roles": _uniq(l["role"] for l in W["linksByTag"].get(p["tag"], []))})
    miss_sen.sort(key=lambda x: (-len(x["u"]["list"]), -x["u"]["value"]))
    for x in miss_sen[:8]:
        p, u, roles = x["p"], x["u"], x["roles"]
        if test(r"calculated", p["desc"]):
            action = "Create the calculated point in the BMS or AI layer."
        elif test(r"API|Data object|Config", jsstr(p.get("obj") if p.get("obj") is not None else ""), ""):
            action = "Set up the data integration."
        else:
            action = "Map to the BACnet object; install the sensor if absent."
        stag = f" ({p['stag']})" if p.get("stag") else ""
        G({"layer": "N", "title": f"Sensor {p['tag']}{stag} not mapped — {p['desc']}",
           "standard": f"Read point for {len(u['list'])} strateg{'y' if len(u['list']) == 1 else 'ies'} ({', '.join(roles)}); {B['sensorStd']}",
           "observed": f"{p['sub']} · {jsstr(p.get('obj'))} · {p.get('unit') or ''}", "evidence": ["Points register", "Traceability"],
           "action": action,
           "priority": "High" if any(r in ("Trigger", "Feedback", "Safety", "Constraint") for r in roles) and len(u["list"]) >= 2 else "Medium",
           "unlock": u["value"], "unlockList": u["list"]})
    if sen_mapped - sen_ver > 0:
        G({"layer": "N", "title": f"{sen_mapped - sen_ver} mapped sensors not verified", "standard": B["verifyStd"],
           "observed": f"{sen_ver} of {len(r_pts)} read points verified", "evidence": ["Points register (Verified column)"],
           "action": "Run end-to-end checks (field value vs BMS vs AI) and set Verified = Y in the matrix.", "priority": "Medium"})

    # CONTROL
    w_pts = [p for p in W["P"] if "W" in str(p["dir"]) and ST[p["tag"]]["s"] != 3]
    cw = cv = 0.0
    for p in w_pts:
        w = max(1, p["nW"])
        cw += w
        cv += w * vnum(p["tag"])
    out_cov = cv / cw if cw else 0
    ctrl = [s for s in appS if not s["mgmt"]]
    closed = [s for s in ctrl if s["fbMapped"] and s["outsMapped"]]
    if G3:
        safe_ok = [t for t in _uniq(l["tag"] for l in W["L"] if l["role"] == "Safety" and l["s"] in SB and SB[l["s"]]["app"])
                   if t in ST and ST[t]["s"] != 3]
    else:
        # All four AI safety tags are required; distinguish register presence from mapping status (Fix 3).
        safe_ok = list(ref.SAFETY_TAGS)

    def _safe_label(t: str) -> str:
        if t not in W["byTag"]:
            return f"{t} not in register"
        return f"{t} listed, not mapped"

    safe_mapped = [t for t in safe_ok if t in W["byTag"] and vpos(t)]
    safety = len(safe_mapped) / len(safe_ok) if safe_ok else 0
    active_frac = jsum(1 for s in appS if s["status"] in ("active", "unverified")) / len(appS) if appS else 0
    c_score = jsround(100 * (0.35 * out_cov + 0.25 * (len(closed) / len(ctrl) if ctrl else 0) + 0.2 * safety + 0.2 * active_frac))
    safe_miss = [t for t in safe_ok if t not in W["byTag"] or vzero(t)]
    safe_miss_labels = [_safe_label(t) for t in safe_miss]
    all_cost = jsum(s["cost"] for s in appS)
    if safe_miss:
        if G3:
            more = f" +{len(safe_miss) - 6}" if len(safe_miss) > 6 else ""
            G({"layer": "C", "title": f"{len(safe_miss)} G36 safety and alarm points not mapped",
               "standard": "G36 §4 protective inputs (freeze, emergency, fault and alarm points) referenced by §5 sequences",
               "observed": f"{len(safe_mapped)} of {len(safe_ok)} mapped; missing {', '.join(safe_miss[:6])}{more}",
               "evidence": ["Point_Mapping", "Traceability_Matrix"],
               "action": "Map these points before AI writes; protective sequences and alarms cannot be verified without them.",
               "priority": "High", "unlock": all_cost, "unlockList": [s["n"] for s in appS]})
        else:
            G({"layer": "C", "title": f"AI safety layer incomplete: {', '.join(safe_miss_labels)}",
               "standard": "Matrix write rule: AI writes at priority 13, releases on disable or heartbeat loss > 5 min",
               "observed": (f"{len(safe_mapped)} of {len(safe_ok)} safety points mapped; "
                            + ", ".join(safe_miss_labels)),
               "evidence": ["Legend", "Points register"],
               "action": "Map AI enable and heartbeat; configure BMS fallback to local schedules on heartbeat loss. No AI writes until done.",
               "priority": "High", "unlock": all_cost, "unlockList": [s["n"] for s in appS]})
    open_ = [s for s in ctrl if not (s["fbMapped"] and s["outsMapped"])]
    if open_:
        G({"layer": "C", "title": f"{len(open_)} control strategies cannot run closed loop",
           "standard": "Each write needs a mapped output and a feedback point to confirm the result",
           "observed": ", ".join(f"#{s['n']}{'' if s['outsMapped'] else ' (output)'}{'' if s['fbMapped'] else ' (feedback)'}" for s in open_),
           "evidence": ["Traceability", "Points register"],
           "action": "Map the missing output and feedback points; witness-test each write against its commissioning test.", "priority": "High"})
    miss_w = sorted([p for p in w_pts if ST[p["tag"]]["s"] == 0], key=lambda p: -p["nW"])
    for p in miss_w[:6]:
        u = unlock_for(p["tag"])
        stag = f" ({p['stag']})" if p.get("stag") else ""
        G({"layer": "C", "title": f"Write point {p['tag']}{stag} not mapped — {p['desc']}",
           "standard": f"Output for {p['nW']} strateg{'y' if p['nW'] == 1 else 'ies'}", "observed": f"{p['sub']} · {jsstr(p.get('obj'))}",
           "evidence": ["Points register"],
           "action": f"Expose {p['tag']} as a writable {jsstr(p.get('obj'))} with a relinquish default; test at priority 13.",
           "priority": "High" if p["nW"] >= 2 else "Medium", "unlock": u["value"], "unlockList": u["list"]})

    scores = {"D": d_score, "S": s_score, "B": b_score, "N": n_score, "C": c_score}
    overall = jsround(jsum(scores[l["k"]] for l in ref.LAYERS) / 5)
    pr = {"High": 0, "Medium": 1, "Low": 2}
    gaps.sort(key=lambda g: (pr[g["priority"]], -((g.get("cost") or 0) + (g.get("unlock") or 0) * 0.01)))
    tot_g = jsum(s["gkwh"] for s in strat)
    tot_w = jsum(s["wkl"] for s in strat)
    tot_k = jsum(s["kwh"] for s in strat)
    tot_c = jsum(g.get("cost") or 0 for g in gaps)

    # correlations — point references from the active basis only
    def grp_pt(st: str) -> str | None:
        a = [p for p in W["P"] if (p.get("stag") or p["tag"]) == st and p["tag"] in ST and ST[p["tag"]]["s"] != 3]
        if not a:
            return None
        m = jsum(1 for p in a if ST[p["tag"]]["s"] >= 1)
        return f"{st} {STNAME[ST[a[0]['tag']]['s']].lower()}" if len(a) == 1 else f"{st} {m}/{len(a)} mapped"

    def pts_txt(lst: list[str]) -> str:
        return ", ".join(x for x in (grp_pt(t) for t in lst) if x) or f"No {B['short']} point for this check"

    CP = ({"hours": ["ZN-OCC", "ZN-T"], "comfort": ["ZN-T", "ZN-TSP-ADJ"], "meter": []} if G3 else
          {"hours": ["OSS-START", "ZN-OCC"], "comfort": ["ZN-CSP"], "meter": ["EM-HVAC-KW"]})
    corr = []
    sched, sp_txt = schedule_text(man), setpoint_text(man)  # evidence wording only; neither sets hours or setpoint
    hrs_bad = isfin(LF) and LF - exp_lf > 0.03
    corr.append({"key": "hours", "topic": "Operating hours vs consumption",
                 "manual": M.get("hoursText") or (f"Run schedule {sched}; weekly hours not stated (assuming {jsstr(S['hours'])} h/week)"
                                                  if sched else f"Not stated (assuming {jsstr(S['hours'])} h/week)"),
                 "data": f"Load factor {fmt(LF, 2)} vs expected {fmt(exp_lf, 2)}" if isfin(LF) else "No demand data",
                 "points": pts_txt(CP["hours"]), "ok": not hrs_bad,
                 "verdict": (("Consumption implies plant runs beyond documented hours; G36 §5.4 / §5.15 scheduling, warm-up and setback are not in place."
                              if G3 else "Consumption implies plant runs beyond documented hours; strategy #1 and #2 setback are not in place.")
                             if M.get("hoursText") else
                             f"Consumption is above what {jsstr(S['hours'])} h/week would give, but the manual does not state the weekly hours, "
                             "so this is not evidence that scheduling or setback is missing. Enter the operating hours to test it.")
                 if hrs_bad else "Consistent with documented hours."})
    zr = M.get("zoneReset")
    if zr:
        lo, hi = zr
        sp_bad = lo < 21 or hi > 25
        sp_manual = f"{jsstr(lo)}–{jsstr(hi)} °C reset" + (f" (fixed {jsstr(zsp)} °C)" if isfin(zsp) else "")
        sp_verdict = (f"Reset range {jsstr(lo)}–{jsstr(hi)} °C extends outside the 21–25 °C comfort limits; tighten limits and apply G36 §5.3."
                      if G3 else f"Reset range {jsstr(lo)}–{jsstr(hi)} °C extends outside the 21–25 °C comfort limits; tighten limits via #2.")
    else:
        sp_bad = isfin(zsp) and zsp < 23
        sp_manual = f"{jsstr(zsp)} °C, deadband {jsstr(dbd) if dbd is not None else '?'} °C" if isfin(zsp) else (sp_txt or "Not stated")
        sp_verdict = ("Low fixed setpoint amplifies cooling-season load; apply G36 §5.3 occupied and unoccupied setpoint limits."
                      if G3 else "Low fixed setpoint amplifies cooling-season load; the #2 band can be applied as ZN-CSP is writable.")
    corr.append({"key": "comfort", "topic": "Comfort setpoint vs seasonal load",
                 "manual": sp_manual,
                 "data": f"Summer swing {pct(swing)}" if isfin(swing) else "—", "points": pts_txt(CP["comfort"]), "ok": not sp_bad,
                 "verdict": sp_verdict if sp_bad else "Setpoint within 21–25 °C design limits.",
                 "band": {"lo": zr[0], "hi": zr[1]} if zr else None})
    fixed_n = [s for s in ctrl_app if s["mf"]["state"] == "no"]
    ready_fixed = [s for s in fixed_n if s["rd"] >= 0.6 and s["n"] not in blocked_strats]
    corr.append({"key": "seq", "topic": "Manual sequences vs " + ("G36 point readiness" if G3 else "matrix readiness"),
                 "manual": f"{len(fixed_n)} of {len(ctrl_app)} control strategies documented as fixed / disabled", "data": "—",
                 "points": f"{len(ready_fixed)} of those have ≥ 60% points ready", "ok": not fixed_n,
                 "verdict": f"Quick wins: {', '.join('#' + str(s['n']) for s in ready_fixed)} can be enabled with little new hardware."
                 if ready_fixed else "No low-hanging control changes.",
                 "fixed": [s["n"] for s in fixed_n], "ready": [s["n"] for s in ready_fixed]})
    if M.get("contract"):
        corr.append({"key": "contract", "topic": "Contract demand vs metered demand", "manual": f"Contract {fmt(M['contract'])} kVA",
                     "data": f"Max {fmt(max_kva)} kVA", "points": pts_txt(CP["meter"]), "ok": not (max_kva < M["contract"] * 0.8),
                     "verdict": "Over-contracted; minimum billing on unused capacity." if max_kva < M["contract"] * 0.8 else "Appropriately sized."})
    if G3:
        a = [p for p in W["P"] if test(r"FILT-DP$|-ALM$|-FLT$", p.get("stag") or "", "") and p["tag"] in ST and ST[p["tag"]]["s"] != 3]
        mt_n = len(a)
        mt_m = jsum(1 for p in a if ST[p["tag"]]["s"] >= 1)
        mt_txt = f"{mt_m} of {mt_n} filter-pressure and fault / alarm points mapped (G36 §4)"
    else:
        mt = [t for t in ("AHU-FLT-DP", "RUNHRS", "CMMS-WO", "FAN-VIB") if t in W["byTag"]]
        mt_n = len(mt)
        mt_m = jsum(1 for t in mt if vpos(t))
        mt_txt = f"{mt_m} of {mt_n} condition points mapped ({', '.join(mt)})"
    mt_ok = (mt_m / mt_n >= 0.6 if mt_n else False) if G3 else mt_m >= 3
    corr.append({"key": "maint", "topic": "Maintenance regime vs condition data " + ("(G36 §5 AFDD)" if G3 else "(#19)"),
                 "manual": "Calendar-based schedules" if test(r"quarterly|monthly|annual", man) else "No regime stated",
                 "data": "—", "points": mt_txt, "ok": mt_ok,
                 "verdict": "Condition data supports predictive maintenance." if mt_ok else "Predictive maintenance cannot run; maintenance stays calendar-driven.",
                 "mtN": mt_n, "mtM": mt_m})

    cnt = [0, 0, 0, 0]
    for p in W["P"]:
        if p["tag"] in ST:
            cnt[ST[p["tag"]]["s"]] += 1
    req_n = jsum(1 for p in W["P"] if p["tag"] in ST and ST[p["tag"]]["s"] != 3)
    miss_n = jsum(1 for p in W["P"] if p["tag"] in ST and ST[p["tag"]]["s"] == 0)
    has_cost = base["hasCost"]
    cost_src = {"manual": bill_src == "manual", "bills": has_cost, "months": n,
                "energy": jmax(0, base["totCost"] - base["demCharges"]) if has_cost else annual * rate,
                "demand": base["demCharges"], "rate": rate, "kwh": annual}
    gas, water = base["gas"], base["water"]

    def pt_view(p: dict) -> dict:
        return {k: p.get(k) for k in ("id", "tag", "stag", "desc", "sub", "obj", "unit", "dir", "nR", "nW", "uses")}

    strat_out = []
    for s in strat:
        strat_out.append({k: v for k, v in s.items() if k not in ("links",)})
    if g36:
        for x in g36["secs"]:
            x["top"] = [pt_lab(t) for t, _ in sorted(x["miss"].items(), key=lambda kv: -kv[1])[:4]]
    G36d = ref.g36()
    safe_rows = []
    for t in safe_ok:
        s = ST[t]["s"] if t in ST else 0
        if s == 2:
            detail = "verified"
        elif s == 1:
            detail = "mapped"
        elif s == 3:
            detail = "N/A"
        elif t not in W["byTag"]:
            detail = "not in register"
        else:
            detail = "required for supervisory AI — not on site yet"
        safe_rows.append({
            "tag": t,
            "desc": W["byTag"][t]["desc"] if t in W["byTag"] else "not in register",
            "s": s,
            "ref": (ST[t].get("ref") if t in ST else "") or "",
            "detail": detail,
        })
    return {
        "manText": man, "billSrc": bill_src, "EX": EX, "costSrc": cost_src, "basis": basis, "reqN": req_n, "missN": miss_n,
        "g36": g36, "clauseReady": clause_ready, "S": S, "M": M, "rows": rows, "err": err, "annual": annual, "maxKva": max_kva,
        "avgPF": avg_pf, "cost": cost + gas["cost"] + water["cost"], "elecCost": cost,
        "water": {k: water[k] for k in ("annual", "cost", "rate", "months", "hasCost", "share", "towerW")}, "totW": tot_w,
        "gas": {k: gas[k] for k in ("annual", "cost", "rate", "months", "hasCost", "err")}, "totG": tot_g, "rate": rate,
        "LF": LF, "expLF": exp_lf, "EUI": EUI, "hvacKWh": hvac_kwh, "strat": strat_out, "appS": [s["n"] for s in appS],
        "domScore": dom_score, "subArr": [{**{k: v for k, v in g.items() if k != "missing"},
                                           "missing": [{"tag": p["tag"], "uses": p["uses"]} for p in g["missing"]]} for g in sub_arr],
        "scores": scores, "overall": overall, "gaps": gaps, "corr": corr, "totK": tot_k, "totC": tot_c, "raw": combo["raw"],
        "senCov": sen_cov, "senMapped": sen_mapped, "senVer": sen_ver, "rPtsN": len(r_pts),
        "wPts": [{**pt_view(p), "s": ST[p["tag"]]["s"]} for p in w_pts], "outCov": out_cov,
        "closed": [s["n"] for s in closed], "ctrl": [s["n"] for s in ctrl],
        "safeOk": safe_ok, "safeMapped": safe_mapped,
        "safe": safe_rows,
        "activeFrac": active_frac, "roleComp": role_comp, "docComp": doc_comp, "align": align, "conf": conf,
        "missSen": [{"p": pt_view(x["p"]), "u": x["u"], "roles": x["roles"]} for x in miss_sen],
        "missW": [pt_view(p) for p in miss_w], "swing": swing, "cnt": cnt,
        "wbInfo": {"S": len(W["S"]), "P": len(W["P"]), "L": len(W["L"]), "g36P": len(G36d["P"]), "g36C": len(G36d["C"])},
        "ts": inp.get("ts") or datetime.now(),
    }
