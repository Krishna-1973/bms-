"""ASHRAE Guideline 36-2021 point basis: workbook build, equipment applicability, roles and statuses."""
from __future__ import annotations

import copy
from functools import cache

from .. import reference as ref
from ..jsutil import test
from ..patterns import G36EQ_RULES, G36X, G36ZONE_A, g36_cond_ok


def g36_equip(t: str) -> dict[str, bool]:
    on: dict[str, bool] = {}
    any_on = False
    for k, f in G36EQ_RULES.items():
        on[k] = bool(t and f(t))
        any_on = any_on or on[k]
    if not any_on:
        for k in ("AHU-MZ", "VAV-RH", "CHW", "HW"):
            on[k] = True
    return on


def g36_applicable(p: dict, t: str, eq_on: dict[str, bool]) -> bool:
    if not eq_on.get(p.get("eq0")):
        return False
    if p.get("req") == "O":
        return False
    spec = [c for c in p.get("cond") or [] if not test(r"^base point list$|^4\.\d|^see note", c)]
    if spec:
        return any(g36_cond_ok(c, t) for c in spec)
    if p.get("req") == "A" and p.get("stag") in G36ZONE_A:
        return test(G36ZONE_A[p["stag"]], t)
    return True


def g36_sub(d: dict) -> str:
    e = d["eq"]
    if test(r"^ZN-", d["tag"], "") or e in ref.G36ZONE_EQ:
        return "Zones & terminals"
    if e in ("AHU-MZ", "AHU-SZ", "AHU-DFDD"):
        return "Air handling"
    if e == "CHW":
        return "Heat rejection" if test(r"^(CT-|CW|CWP-|CH-CW|CH-COND|WSE-CW)", d["tag"], "") else "Chilled water plant"
    if e == "HW":
        return "Heating"
    if e == "EF":
        return "Exhaust"
    return "Other"


def g36_role(p: dict, is_out: bool) -> str:
    if is_out:
        return "Output"
    d = f"{p['desc']} {p.get('stag') or p['tag']}"
    if test(r"freez|low.?limit|high.?static|smoke|fire|emergency|EMG|HP-SIG|alarm|ALM|fault|FLT|\blevel\b|LVL", d):
        return "Safety"
    if test(r"status|STS|proof|end.?switch|\bopen\b|closed|OPN|CLS|position|POS|feedback", d):
        return "Feedback"
    return "Input"


@cache
def g36_clauses_prepped() -> tuple[dict, ...]:
    """Each clause names suggested tags; expand them to the Point IDs of the clause's own equipment types."""
    G = ref.g36()
    by: dict[str, list[dict]] = {}
    for d in G["P"]:
        by.setdefault(d["tag"], []).append(d)

    def ex(c: dict, ts: list[str]) -> list[str]:
        out: dict[str, None] = {}
        for t in ts:
            allp = by.get(t, [])
            m = allp if "ALL" in c["eqs"] else [d for d in allp if d["eq"] in c["eqs"]]
            for d in (m if m else allp):
                out[d["id"]] = None
        return list(out)

    return tuple({**c, "ii": ex(c, c["i"]), "oo": ex(c, c["o"])} for c in G["C"])


def g36_clause_on(c: dict, eq_on: dict[str, bool]) -> bool:
    return "ALL" in c["eqs"] or any(eq_on.get(e) for e in c["eqs"])


def _match(x: dict, c: dict) -> bool:
    if c["sec"] not in x["sec"]:
        return False
    if "ty" in x:
        return test(x["ty"], c["ty"], "")
    return test(x["re"], c["ti"])


@cache
def _build_g36_wb() -> dict:
    G = ref.g36()
    base = ref.default_wb()
    P = []
    for i, d in enumerate(G["P"]):
        E = G["EQ"].get(d["eq"]) or {}
        req = "Required" if d["req"] == "R" else "If applicable" if d["req"] == "A" else "Optional"
        cond = d["cond"] or []
        cond_txt = " — " + "; ".join(cond) if cond and not test(r"^base point list$", cond[0]) else ""
        hay = " · " + d["hay"] if d.get("hay") else ""
        P.append({
            "id": "G" + str(i + 1).zfill(3), "tag": d["id"], "stag": d["tag"], "desc": d["desc"],
            "eq": E.get("name") or d["eq"], "eq0": d["eq"], "obj": d.get("obj"), "unit": d.get("unit"),
            "dir": "W" if test(r"^(AO|DO)", d.get("type") or "", "") else "R",
            "note": f"G36 §{E.get('ref') or ''} · tag {d['tag']} · {req}{cond_txt}{hay}",
            "g36": True, "req": d["req"], "cond": cond, "subOverride": g36_sub(d),
            "site": None, "dev": None, "ver": None,
        })
    g_by = {p["tag"]: p for p in P}
    clauses = g36_clauses_prepped()
    L: list[dict] = []
    idx: dict[tuple[int, str], dict] = {}

    def add(s: int, tag: str, rw: str, role: str, why: str) -> None:
        ex = idx.get((s, tag))
        if ex:
            if ex["rw"] != rw:
                ex["rw"] = "R+W"
            if role == "Output":
                ex["role"] = "Output"
            return
        link = {"s": s, "tag": tag, "rw": rw, "role": role, "why": why}
        idx[(s, tag)] = link
        L.append(link)

    for s in base["S"]:
        x = G36X.get(s["n"])
        if not x:
            continue
        for c in clauses:
            if not _match(x, c):
                continue
            for t in c["ii"]:
                add(s["n"], t, "R", g36_role(g_by[t], False), f"G36 {c['id']}")
            for t in c["oo"]:
                if s["n"] == 19:
                    add(s["n"], t, "R", "Input", f"G36 {c['id']} (monitored for fault detection)")
                else:
                    add(s["n"], t, "W", "Output", f"G36 {c['id']}")
    # G36 gives each output to one sequence: the owner is the strategy whose clauses use that output most
    oc: dict[str, dict[int, int]] = {}
    for st in base["S"]:
        x = G36X.get(st["n"])
        if not x or st["n"] == 19:
            continue
        for c in clauses:
            if _match(x, c):
                for t in c["oo"]:
                    oc.setdefault(t, {})
                    oc[t][st["n"]] = oc[t].get(st["n"], 0) + 1
    owner = {t: sorted(m.items(), key=lambda kv: (-kv[1], kv[0]))[0][0] for t, m in oc.items()}
    writers: dict[str, list[int]] = {}
    for l in L:
        if "W" in l["rw"] and owner.get(l["tag"]) == l["s"]:
            ws = writers.setdefault(l["tag"], [])
            if l["s"] not in ws:
                ws.append(l["s"])
    names = {s["n"]: s["name"] for s in base["S"]}
    C = [{"tag": tag, "desc": g_by[tag]["desc"],
          "by": ", ".join(f"#{n} {names[n]}" for n in sorted(v)), "n": len(v),
          "rule": "G36 §5.1: one sequence owns each output"}
         for tag, v in writers.items() if len(v) > 1]
    S = [{**s, "scope": "G36" if G36X.get(s["n"]) else "AIRAH"} for s in base["S"]]
    return {"S": S, "P": P, "L": L, "C": C}


def build_g36_wb() -> dict:
    return copy.deepcopy(_build_g36_wb())


def _h(t: str) -> int:
    x = 7
    for ch in t:
        x = (x * 31 + ord(ch)) & 0xFFFFFFFF
    return x % 100


def sample_status_g36(wb: dict) -> dict[str, dict]:
    sample = ref.sample_site()
    unmapped, verified = sample["unmapped"], sample["verified"]
    inv = {g: a for a, g in ref.AIRAH2G36.items()}
    a_tags = {p["tag"] for p in ref.default_wb()["P"]}
    st: dict[str, dict] = {}
    for p in wb["P"]:
        a = inv.get(p["stag"]) or p["stag"]
        if a in a_tags:
            s = 0 if a in unmapped else 2 if a in verified else 1
        else:
            v = _h(p["tag"])
            if p["req"] == "R":
                s = 0 if v < 30 else 2 if v < 50 else 1
            elif p["req"] == "A":
                s = 0 if v < 50 else 1
            else:
                s = 3 if v < 70 else 1
        st[p["tag"]] = {"s": s, "ref": "", "user": False}
    return st


def apply_g36_status(wb: dict, res: dict) -> tuple[dict[str, dict], dict[str, str]]:
    """Apply a read G36 workbook ({st, cst}). Returns (statuses, clause statuses)."""
    passed: set[str] = set()
    for c in g36_clauses_prepped():
        if test(r"pass|pre-?functional ok", res["cst"].get(c["id"]) or ""):
            passed.update(c["ii"])
            passed.update(c["oo"])
    st: dict[str, dict] = {}
    for p in wb["P"]:
        r = res["st"].get(p["tag"])
        st[p["tag"]] = dict(r) if r else {"s": 0, "ref": "", "user": False}
        if st[p["tag"]]["s"] == 1 and p["tag"] in passed:
            st[p["tag"]]["s"] = 2
    return st, dict(res["cst"])
