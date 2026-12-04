"""The Python engines must reproduce the original browser app.

Every scenario in tests/fixtures/scenarios/scenarios.json was run through legacy/original.html by
scripts/js_baselines.py (results in tests/fixtures/scenarios/<name>.json). Here the same spec is turned into engine
inputs and run through the Python engines; scores, savings, finance, NABERS and point statuses must agree.
"""
from __future__ import annotations

import copy
import json
import math
from datetime import datetime
from pathlib import Path

import pytest

from app.document_processing.manual import apply_site_suggestions
from app.document_processing.pointlist import match_point_list
from app.engines import reference as ref
from app.engines.airah import default_workbook, fresh_status
from app.engines.ashrae_g36 import apply_g36_status
from app.engines.jsutil import decode_nonfinite
from app.engines.pipeline import run
from app.engines.sample import sample_site_settings

SCEN = Path(__file__).parent / "fixtures" / "scenarios"
SPECS = {s["name"]: s for s in json.loads((SCEN / "scenarios.json").read_text(encoding="utf-8"))}
REL = 0.005


def scenario_input(spec: dict) -> dict:
    """Engine inputs equivalent to what js_harness.js sets in the original page for this spec."""
    basis = spec.get("basis", "AIRAH")
    sample = ref.sample_site()
    site = copy.deepcopy(sample["site"])
    user = set()
    for k, v in (spec.get("site") or {}).items():
        site[k] = v
        user.add(k)
    tx = spec.get("texts") or {}
    texts = {"bills": tx.get("bills", sample["bills_csv"]), "gas": tx.get("gas", ""), "water": tx.get("water", ""),
             "manual": tx.get("manual", sample["manual"])}
    apply_site_suggestions(site, texts["manual"], user, "")
    site["user_fields"] = sorted(user)

    wb = default_workbook(basis)
    st = fresh_status(basis, wb)
    cst: dict = {}
    if spec.get("status") == "unmapped":
        st = {p["tag"]: {"s": 0, "ref": "", "user": False} for p in wb["P"]}
    if spec.get("g36_status"):
        st, cst = apply_g36_status(wb, {"st": spec["g36_status"]["st"], "cst": spec["g36_status"].get("cst") or {}})
    if spec.get("pointlist"):
        st = match_point_list(wb, st, spec["pointlist"])["st"]
    for tag, e in (spec.get("edits") or {}).items():
        st[tag] = {**st[tag], **e, "user": True}

    nab = {"on": True, "type": "75", "ref": 75, **(spec.get("nabers") or {})}
    return {"basis": basis, "wb": wb, "st": st, "cst": cst, "site": site, "texts": texts,
            "finance": {**ref.FINANCE_DEFAULTS, **(spec.get("finance") or {})}, "nabers": nab, "ts": datetime.now()}


def load(name: str) -> dict:
    return decode_nonfinite(json.loads((SCEN / f"{name}.json").read_text(encoding="utf-8")))


def close(a, b, rel=REL) -> bool:
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        if math.isnan(a) and math.isnan(b):
            return True
        if math.isinf(a) or math.isinf(b):
            return a == b
        return math.isclose(a, b, rel_tol=rel, abs_tol=1e-6)
    return a == b


@pytest.fixture(scope="module", params=sorted(SPECS))
def case(request):
    inp = scenario_input(SPECS[request.param])
    return request.param, inp, run(inp), load(request.param)


def test_site_settings_filled_from_manual():
    site, _ = sample_site_settings()
    js = load("airah_sample")["site"]
    assert site["name"] == js["name"]
    assert site["currency"] == js["cur"]
    for k in ("area", "hours", "bench", "hvac", "dem", "rate"):
        assert close(float(site[k]), float(js[k])), k


def test_site_inputs(case):
    _, _, R, J = case
    for k, v in J["S"].items():
        assert close(R["S"][k], v), k


def test_scores_exact(case):
    _, _, R, J = case
    assert R["scores"] == J["scores"]
    assert R["overall"] == J["overall"]


def test_headline_figures(case):
    _, _, R, J = case
    for k in ("annual", "cost", "elecCost", "totK", "totC", "totG", "totW", "rate", "LF", "expLF", "EUI", "swing", "maxKva",
              "hvacKWh", "reqN", "missN", "clauseReady", "roleComp", "docComp", "align", "senCov", "senMapped", "senVer",
              "outCov", "activeFrac"):
        assert close(R[k], J[k]), k
    assert R["billSrc"] == J["billSrc"]
    assert set(R["costSrc"]) == set(J["costSrc"])
    for k, v in J["costSrc"].items():
        assert close(R["costSrc"][k], v), ("costSrc", k)
    assert list(R["domScore"]) == list(J["domScore"])
    for k, v in J["domScore"].items():
        assert close(R["domScore"][k], v), k


def test_point_statuses_after_auto_na(case):
    _, inp, _, J = case
    assert {t: v["s"] for t, v in inp["st"].items()} == J["st"]


def test_strategies(case):
    _, _, R, J = case
    assert len(R["strat"]) == len(J["strat"])
    for s, j in zip(R["strat"], J["strat"]):
        assert s["n"] == j["n"]
        assert s["status"] == j["status"], s["n"]
        assert s["mf"]["state"] == j["mf"]["state"], s["n"]
        # Approved change (docs/VALIDATION.md D12): a sentence the page wrapped is read whole, so the quote is the whole
        # sentence where the original stopped at the line break.
        assert " ".join(j["mf"]["quote"].split()) in " ".join(s["mf"]["quote"].split()), s["n"]
        for k in ("rd", "kwh", "gkwh", "wkl", "cost"):
            assert close(s[k], j[k]), (s["n"], k)
        for k in ("miss", "missingRoles", "docMissing", "app", "mgmt", "fbMapped", "outsMapped", "roles"):
            assert s[k] == j[k], (s["n"], k)


def _outside_quotes(s):
    import re
    if not isinstance(s, str):
        return s
    # Fix 1 / D15: every manual state shows the clause (or "not found"); page is evidence-only
    s = re.sub(r", p\.\d+", "", s)
    s = re.sub(r"Manual \((?:partial|described)\): “[^”]*”", "Manual describes it; points not verified", s)
    s = re.sub(r"Manual \(fixed\): “([^”]*)”", r'Manual: “\1”', s)
    s = s.replace("not found · point readiness", "Not described in manual · point readiness")
    return re.sub(r"“[^”]*”", "“…”", s)


def test_gaps_text_and_values(case):
    _, _, R, J = case
    assert len(R["gaps"]) == len(J["gaps"])
    for g, j in zip(R["gaps"], J["gaps"]):
        for k in ("layer", "title", "standard", "observed", "evidence", "action", "priority"):
            if k in ("observed", "evidence"):  # the manual quote inside may now be the whole sentence (D12)
                assert _outside_quotes(g.get(k)) == _outside_quotes(j.get(k)), (j["title"], k)
            else:
                assert g.get(k) == j.get(k), (j["title"], k)
        for k in ("kwh", "cost", "unlock", "gkwh", "wkl"):
            assert close(g.get(k) or 0, j.get(k) or 0), (j["title"], k)
        assert (g.get("unlockList") or []) == (j.get("unlockList") or [])


def test_subsystems_sensors_control(case):
    _, _, R, J = case
    assert len(R["subArr"]) == len(J["subArr"])
    for g, j in zip(R["subArr"], J["subArr"]):
        assert (g["name"], g["n"], g["na"], g["map"], g["ver"]) == (j["name"], j["n"], j["na"], j["map"], j["ver"])
        assert close(g["cov"] if g["cov"] is not None else -1, j["cov"] if j["cov"] is not None else -1)
        assert [m["tag"] for m in g["missing"]] == j["missing"]
    assert R["safeOk"] == J["safeOk"]
    assert R["safeMapped"] == J["safeMapped"]
    assert R["closed"] == J["closed"]
    assert R["ctrl"] == J["ctrl"]
    assert [x["p"]["tag"] for x in R["missSen"]] == [x["tag"] for x in J["missSen"]]
    for x, j in zip(R["missSen"], J["missSen"]):
        assert x["u"]["list"] == j["u"]["list"] and close(x["u"]["value"], j["u"]["value"]), j["tag"]
    assert [p["tag"] for p in R["missW"]] == J["missW"]


def test_correlations(case):
    _, _, R, J = case
    assert len(R["corr"]) == len(J["corr"])
    for c, j in zip(R["corr"], J["corr"]):
        for k in ("key", "topic", "manual", "data", "points", "ok", "verdict"):
            assert c.get(k) == j.get(k), (j["key"], k)
        for k in ("fixed", "ready"):
            if k in j:
                assert c[k] == j[k], (j["key"], k)


def test_g36_clauses(case):
    name, inp, R, J = case
    if inp["basis"] != "G36":
        assert R["g36"] is None and J.get("g36") is None
        return
    for k in ("tot", "ready", "part", "tested", "pass", "eq"):
        assert R["g36"][k] == J["g36"][k], (name, k)
    assert len(R["g36"]["secs"]) == len(J["g36"]["secs"])
    for s, j in zip(R["g36"]["secs"], J["g36"]["secs"]):
        assert (s["sec"], s["name"], s["tot"], s["ready"], s["part"], s["pass"], s["miss"]) == \
            (j["sec"], j["name"], j["tot"], j["ready"], j["part"], j["pass"], j["miss"])


def test_finance(case):
    _, _, R, J = case
    F, JF = R["F"], J["F"]
    for k, v in JF["A"].items():
        assert close(F["A"][k], v), k
    for k in ("capex", "sav", "opex", "net", "npv", "irr", "payYr", "simple", "co2", "co2Sav", "life", "ptsTotal", "stratK",
              "stratG", "projAnnual", "projEUI"):
        assert close(F[k], JF[k]), k
    assert len(F["cf"]) == len(JF["cf"])
    assert all(close(a, b) for a, b in zip(F["cf"], JF["cf"]))
    assert all(close(a, b) for a, b in zip(F["cum"], JF["cum"]))
    assert [e["nm"] for e in F["EU"]] == [e["nm"] for e in JF["EU"]]
    assert all(close(a["kwh"], b["kwh"]) for a, b in zip(F["EU"], JF["EU"]))
    assert len(F["phases"]) == len(JF["phases"])
    for p, j in zip(F["phases"], JF["phases"]):
        assert p["ph"] == j["ph"] and p["list"] == j["list"] and p["pts"] == j["pts"]
        for k in ("kwh", "sav", "capex", "pay"):
            assert close(p[k], j[k]), (p["ph"], k)
    for k, v in JF["split"].items():
        assert close(F["split"][k], v), k


def test_nabers(case):
    _, _, R, J = case
    if J["NAB"] is None:
        assert R["NAB"] is None
        return
    for k in ("ref", "type", "area", "gw", "beforeI", "afterI", "b", "a"):
        assert close(R["NAB"][k], J["NAB"][k]), k


def test_capex_scenarios_have_payback_and_irr():
    R = run(scenario_input(SPECS["airah_capex"]))
    F = R["F"]
    assert F["capex"] > 0
    assert F["ptsTotal"] > 0
    assert math.isfinite(F["payYr"]) and F["payYr"] > 0
    assert math.isfinite(F["irr"])
