"""ASHRAE Guideline 36-2021 sequence clause readiness and evidence."""
from __future__ import annotations

from .. import reference as ref
from ..jsutil import jsum, test
from .catalogue import g36_clause_on, g36_clauses_prepped


def g36_clauses(eq_on: dict[str, bool], ST: dict[str, dict], cst: dict[str, str] | None) -> dict:
    G = ref.g36()
    cst = cst or {}
    res: dict[str, dict] = {}
    tot = ready = part = tested = passed = 0
    for c in g36_clauses_prepped():
        if not g36_clause_on(c, eq_on):
            continue
        pts = [t for t in dict.fromkeys(c["ii"] + c["oo"]) if ST.get(t) and ST[t]["s"] != 3]
        if not pts:
            continue
        m = jsum(1 for t in pts if ST[t]["s"] >= 1)
        sec = res.get(c["sec"])
        if sec is None:
            sec = res[c["sec"]] = {"sec": c["sec"], "name": G["SEC"].get(c["sec"]) or c["sec"], "tot": 0, "ready": 0,
                                   "part": 0, "pass": 0, "miss": {}}
        sec["tot"] += 1
        tot += 1
        s = cst.get(c["id"]) or ""
        if s and not test(r"not started", s):
            tested += 1
        if test(r"pass", s):
            passed += 1
            sec["pass"] += 1
        if m == len(pts):
            sec["ready"] += 1
            ready += 1
        else:
            if m > 0:
                sec["part"] += 1
                part += 1
            for t in pts:
                if ST[t]["s"] == 0:
                    sec["miss"][t] = sec["miss"].get(t, 0) + 1
    secs = sorted(res.values(), key=lambda x: int(x["sec"].split(".")[1]))
    eq = [G["EQ"][k]["name"] if k in G["EQ"] else k for k, v in eq_on.items() if v]
    return {"secs": secs, "tot": tot, "ready": ready, "part": part, "tested": tested, "pass": passed, "eq": eq}
