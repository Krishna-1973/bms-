"""The database adapters hand the engines the same inputs the original page used: a building stored in the normalised
tables reproduces the recorded JS scenario results."""
from __future__ import annotations

import copy
from datetime import datetime

import pytest
from test_engines_parity import SPECS, close, load, scenario_input

from app.core.database import session_factory
from app.engines.pipeline import run
from app.models import Building, BuildingProfile, FinancialAssumptions, MatrixUpload, Project
from app.repositories import MappingRepository
from app.services import engine_inputs as ei


@pytest.fixture
def db(migrated_db):
    s = session_factory()()
    yield s
    s.rollback()
    s.close()


def store(db, spec: dict) -> tuple[Building, Project, dict]:
    inp = scenario_input(spec)
    fw = inp["basis"]
    b = Building(name="Scenario " + spec["name"], basis=fw)
    p = BuildingProfile(user_fields=inp["site"]["user_fields"], manual_text=inp["texts"]["manual"],
                        bill_text=inp["texts"]["bills"], gas_text=inp["texts"]["gas"], water_text=inp["texts"]["water"],
                        nabers_on=inp["nabers"]["on"], nabers_type=inp["nabers"]["type"], nabers_ref=inp["nabers"]["ref"])
    ei.write_site(p, inp["site"])
    b.profile = p
    db.add(b)
    db.flush()
    proj = Project(building_id=b.id, name="Default assessment", is_default=True)
    proj.assumptions = FinancialAssumptions(**{k: inp["finance"].get(k) for k in FinancialAssumptions.FIELDS})
    db.add(proj)
    db.add(MatrixUpload(building_id=b.id, framework=fw, source="default", workbook=None, clause_status=inp["cst"]))
    db.flush()
    ei.save_statuses(db, b.id, fw, inp["st"], method="matrix")
    return b, proj, inp


@pytest.mark.parametrize("name", ["airah_sample", "airah_unmapped", "airah_pointlist_edits", "airah_capex_custom_finance",
                                  "g36_clause_status", "g36_office_capex"])
def test_stored_building_reproduces_js_scenario(db, name):
    b, proj, _ = store(db, SPECS[name])
    inp = ei.build_input(db, b, proj, b.basis, datetime.now())
    R = run(copy.deepcopy(inp))
    exp = load(name)
    assert R["overall"] == exp["overall"]
    assert R["scores"] == exp["scores"]
    assert [g["title"] for g in R["gaps"]] == [g["title"] for g in exp["gaps"]]
    for k in ("totC", "totK"):
        assert close(R[k], exp[k]), k
    for k in ("npv", "irr", "pay", "cap"):
        if k in exp["F"]:
            assert close(R["F"][k], exp["F"][k]), k
    nab, enab = R["NAB"] or {}, exp["NAB"] or {}
    assert (nab.get("b"), nab.get("a")) == (enab.get("b"), enab.get("a"))


def test_fingerprint_is_stable_after_saving_auto_na(db):
    b, proj, _ = store(db, SPECS["airah_unmapped"])
    inp = ei.build_input(db, b, proj, "AIRAH", datetime.now())
    work = copy.deepcopy(inp)
    run(work)
    ei.save_statuses(db, b.id, "AIRAH", work["st"])
    fp = ei.fingerprint({**inp, "st": work["st"]})
    assert ei.current_fingerprint(db, b, proj, "AIRAH") == fp
    b.profile.area = (b.profile.area or 0) + 1
    db.flush()
    assert ei.current_fingerprint(db, b, proj, "AIRAH") != fp


def test_pointlist_method_cannot_be_verified(db):
    b, _, inp = store(db, SPECS["airah_unmapped"])
    tag = next(iter(inp["st"]))
    ei.save_statuses(db, b.id, "AIRAH", {tag: {"s": 1, "ref": "x"}}, method="pointlist")
    ei.save_statuses(db, b.id, "AIRAH", {tag: {"s": 2, "ref": "x", "user": True}}, method="pointlist", actor="local")
    row = MappingRepository(db).by_tag(b.id, "AIRAH")[tag]
    assert row.status == 2 and row.method == "manual" and row.verified_by == "local"
