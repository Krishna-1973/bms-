"""The executive report and detailed gap analysis of one analysis run: run pinning, the pair endpoint, the snapshot and
runs endpoints, the review → approval lifecycle, the same_snapshot and kpi_consistency checks (including tampering), the
executive layout helpers, and figures that always equal the stored analysis result."""
from __future__ import annotations

import re
import uuid

import pytest

from app.models import AnalysisRun, GeneratedReport
from app.reports import report_service, validation
from app.reports.render import View, kpi_snapshot
from app.repositories import BuildingRepository, ProjectRepository
from app.services import analysis_service
from app.services.quantification import NOT_QUANTIFIED
from app.services.storage import get_storage

API = "/api/v1"


@pytest.fixture(scope="module")
def site(client):
    r = client.post(f"{API}/demo")
    assert r.status_code == 201, r.text
    b = r.json()
    run = client.post(f"{API}/buildings/{b['id']}/analysis/airah", json={}).json()
    assert run["status"] == "succeeded"
    return {"id": b["id"], "name": b["name"], "run": run}


def _pair(client, bid: str, **body) -> dict:
    r = client.post(f"{API}/buildings/{bid}/reports/pair", json={"framework": "airah", "formats": ["html"],
                                                                 "ai_summary": False, **body})
    assert r.status_code == 201, r.text
    return r.json()


def _err(r, status: int, code: str) -> None:
    assert r.status_code == status, r.text
    assert r.json()["error"]["code"] == code, r.text


def _check(rep: dict, cid: str) -> dict:
    v = rep["validation"]
    return next(c for c in v["checks"] + v["warnings"] if c["id"] == cid)


# ---------------------------------------------------------------- pair, pinning, runs, snapshot

def test_pair_is_rendered_from_one_run_with_identical_figures(client, db, site):
    pair = _pair(client, site["id"])
    ex, gap = pair["executive"], pair["detailed_gap"]
    assert pair["run_id"] == site["run"]["id"] == ex["run_id"] == gap["run_id"]
    for rep in (ex, gap):
        assert rep["status"] == "ready" and rep["validation_status"] in ("passed", "warnings"), rep["validation"]
        assert rep["lifecycle"] == "validated" and rep["calc_version"].startswith("engine ")
        assert _check(rep, "same_snapshot")["ok"] and _check(rep, "kpi_consistency")["ok"]
    # the executive report was re-checked once its companion existed
    assert _check(ex, "same_snapshot")["critical"]
    assert ex["kpis"] == gap["kpis"] and ex["kpis"]["quantified"] is True
    res = db.get(AnalysisRun, uuid.UUID(pair["run_id"])).result
    assert ex["kpis"]["overall"] == res.overall
    assert ex["kpis"]["scores"] == {k: round(v, 2) for k, v in res.scores.items()}
    assert ex["kpis"]["savings"] == pytest.approx(res.annual_savings, abs=1.0)


def test_report_is_pinned_to_the_requested_run(client, site):
    second = client.post(f"{API}/buildings/{site['id']}/analysis/airah", json={}).json()
    assert second["status"] == "succeeded" and second["id"] != site["run"]["id"]
    r = client.post(f"{API}/buildings/{site['id']}/reports/executive",
                    json={"framework": "airah", "formats": ["html"], "ai_summary": False, "run_id": site["run"]["id"]})
    assert r.status_code == 201, r.text
    assert r.json()["run_id"] == site["run"]["id"]
    latest = client.post(f"{API}/buildings/{site['id']}/reports/executive",
                         json={"framework": "airah", "formats": ["html"], "ai_summary": False}).json()
    assert latest["run_id"] == second["id"]

    runs = client.get(f"{API}/buildings/{site['id']}/analysis/runs", params={"framework": "airah"}).json()
    assert [x["id"] for x in runs][:2] == [second["id"], site["run"]["id"]]
    assert all(x["stale"] is False for x in runs if x["status"] == "succeeded")


def test_run_from_another_framework_or_building_is_refused(client, site):
    g36 = client.post(f"{API}/buildings/{site['id']}/analysis/ashrae-g36", json={}).json()
    _err(client.post(f"{API}/buildings/{site['id']}/reports/pair",
                     json={"framework": "airah", "formats": ["html"], "run_id": g36["id"]}), 409, "run_mismatch")
    r = client.post(f"{API}/buildings/{site['id']}/reports/executive",
                    json={"framework": "airah", "formats": ["html"], "run_id": str(uuid.uuid4())})
    assert r.status_code == 404, r.text


def test_snapshot_lists_the_run_inputs_and_its_reports(client, site):
    pair = _pair(client, site["id"], run_id=site["run"]["id"])
    s = client.get(f"{API}/analysis/{site['run']['id']}/snapshot")
    assert s.status_code == 200, s.text
    s = s.json()
    assert s["run_id"] == site["run"]["id"] and s["framework"] == "AIRAH" and s["status"] == "succeeded"
    assert s["input_fingerprint"] == site["run"]["input_fingerprint"] and s["calc_version"].startswith("engine ")
    assert s["overall"] == site["run"]["overall"] and s["inputs"]
    ids = {r["id"] for r in s["reports"]}
    assert {pair["executive"]["id"], pair["detailed_gap"]["id"]} <= ids
    assert client.get(f"{API}/analysis/{uuid.uuid4()}/snapshot").status_code == 404


def test_stale_run_cannot_be_pinned(client):
    b = client.post(f"{API}/demo").json()
    run = client.post(f"{API}/buildings/{b['id']}/analysis/airah", json={}).json()
    client.put(f"{API}/buildings/{b['id']}/profile", json={"hours": 71})
    runs = client.get(f"{API}/buildings/{b['id']}/analysis/runs", params={"framework": "airah"}).json()
    assert runs[0]["id"] == run["id"] and runs[0]["stale"] is True
    _err(client.post(f"{API}/buildings/{b['id']}/reports/pair",
                     json={"framework": "airah", "formats": ["html"], "run_id": run["id"]}), 409, "analysis_stale")
    _err(client.get(f"{API}/buildings/{b['id']}/reports/preview.pdf", params={"framework": "airah"}),
         409, "analysis_stale")


def test_pdf_preview_reports_a_missing_engine(client, site):
    """PDF_ENGINE=off in the test settings, so the preview says why it cannot render instead of failing."""
    r = client.get(f"{API}/buildings/{site['id']}/reports/preview.pdf",
                   params={"framework": "airah", "kind": "executive"})
    _err(r, 503, "pdf_unavailable")


# ---------------------------------------------------------------- lifecycle

def test_review_then_approve(client, site):
    rep = _pair(client, site["id"])["detailed_gap"]
    assert rep["lifecycle"] == "validated" and rep["reviewed_at"] is None
    r = client.post(f"{API}/reports/{rep['id']}/review")
    assert r.status_code == 200, r.text
    assert r.json()["lifecycle"] == "reviewed" and r.json()["reviewed_by"] and r.json()["reviewed_at"]
    first = r.json()["reviewed_at"]
    assert client.post(f"{API}/reports/{rep['id']}/review").json()["reviewed_at"] == first  # idempotent
    r = client.post(f"{API}/reports/{rep['id']}/approve")
    assert r.status_code == 200 and r.json()["lifecycle"] == "approved"
    audit = client.get(f"{API}/buildings/{site['id']}/audit").json()
    items = audit["items"] if isinstance(audit, dict) else audit
    assert {"review", "approve"} <= {a["action"] for a in items if a["entity_id"] == rep["id"]}


def test_review_refused_while_a_critical_check_fails(client, db, site):
    rep = _pair(client, site["id"])["executive"]
    row = db.get(GeneratedReport, uuid.UUID(rep["id"]))
    st = get_storage()
    html = st.get(row.html_key).decode("utf-8")
    block = validation.read_block(html)
    block["runs"][0]["overall"] += 7
    tampered = re.sub(r'<script type="application/json" id="bvd-report-data">.*?</script>',
                      lambda _: validation.data_block(block), html, count=1, flags=re.S)
    st.put(row.html_key, tampered.encode("utf-8"), "text/html; charset=utf-8")
    try:
        _err(client.post(f"{API}/reports/{rep['id']}/review"), 409, "validation_failed")
        assert client.get(f"{API}/reports/{rep['id']}").json()["reviewed_at"] is None
    finally:
        st.put(row.html_key, html.encode("utf-8"), "text/html; charset=utf-8")


def test_unready_report_has_generating_lifecycle(db, site):
    rep = GeneratedReport(status="queued", validation_status="pending")
    assert report_service.lifecycle(rep) == "generating"
    rep.status = "failed"
    assert report_service.lifecycle(rep) == "failed"


# ---------------------------------------------------------------- same_snapshot / kpi_consistency tampering

def _revalidate(client, rid: str) -> dict:
    r = client.post(f"{API}/reports/{rid}/validate")
    assert r.status_code == 200, r.text
    return r.json()


def test_companion_from_another_run_fails_same_snapshot(client, db, site):
    pair = _pair(client, site["id"])
    other = client.post(f"{API}/buildings/{site['id']}/analysis/airah", json={}).json()
    gap = db.get(GeneratedReport, uuid.UUID(pair["detailed_gap"]["id"]))
    original = gap.run_id
    gap.run_id = uuid.UUID(other["id"])
    db.commit()
    try:
        ex = _revalidate(client, pair["executive"]["id"])
        assert ex["validation_status"] == "failed" and "same_snapshot" in ex["validation"]["failed"]
        _err(client.post(f"{API}/reports/{ex['id']}/approve"), 409, "validation_failed")
    finally:
        gap.run_id = original
        db.commit()
    assert _revalidate(client, pair["executive"]["id"])["validation_status"] != "failed"


@pytest.mark.parametrize("target,key,delta", [("companion", "savings", 5000.0), ("companion", "npv", -1.0),
                                              ("self", "overall", 3.0), ("self", "savings", 250.0)])
def test_changed_headline_figure_fails_kpi_consistency(client, db, site, target, key, delta):
    pair = _pair(client, site["id"])
    rid = pair["executive"]["id"]
    row = db.get(GeneratedReport, uuid.UUID(pair["detailed_gap"]["id"] if target == "companion" else rid))
    original = dict(row.kpis)
    row.kpis = {**original, key: original[key] + delta}
    db.commit()
    try:
        ex = _revalidate(client, rid)
        assert "kpi_consistency" in ex["validation"]["failed"], ex["validation"]
    finally:
        row.kpis = original
        db.commit()
    assert _revalidate(client, rid)["validation_status"] != "failed"


def test_kpi_differences_unit():
    k = {"overall": 54, "savings": 100.0, "quantified": True, "scores": {"D": 80}}
    assert validation.kpi_differences(k, dict(k), None) == []
    assert validation.kpi_differences({}, k, None) == []  # reports rendered before figures were recorded
    assert validation.kpi_differences(k, {**k, "savings": 101.0}, None) == ["savings: 100.0 vs companion 101.0"]
    assert "quantified differs from the companion report" in validation.kpi_differences(k, {**k, "quantified": False}, None)
    assert validation.kpi_differences(k, {**k, "scores": {"D": 79}}, None) == ["score D: 80 vs companion 79"]


# ---------------------------------------------------------------- executive layout helpers

def _view(db, site) -> tuple[View, dict, dict]:
    b = BuildingRepository(db).get(uuid.UUID(site["id"]))
    ar = db.get(AnalysisRun, uuid.UUID(site["run"]["id"]))
    project = ProjectRepository(db).get(b.id, ar.project_id)
    R = analysis_service.results(ar)
    x = report_service.extras(db, b, project, ar, None, R)
    return View(R, None, x), R, x


def test_kpi_cards_carry_basis_and_confidence(db, site):
    v, R, x = _view(db, site)
    cards = v.kpi_cards()
    assert len(cards) == len(v.kpis()) >= 6
    assert all(c["basis"] and c["conf"][1] for c in cards)
    spend = next(c for c in cards if c["lab"] in ("Utility spend", "Energy spend"))
    assert spend["conf"][1] == "Measured"  # the demo spend comes from the bills' Cost column
    assert {c["conf"][1] for c in cards if c["lab"] not in ("Utility spend", "Energy spend")} <= \
        {"Indicative", "Assumed", "Excluded"}
    snap = kpi_snapshot(R, x)
    assert snap["overall"] == R["overall"] and snap["savings"] == round(v.F["sav"], 2)


def test_roadmap_approvals_assumptions_and_conclusion(db, site):
    v, R, _ = _view(db, site)
    rows = v.roadmap_rows()
    assert [r["label"] for r in rows][0].startswith("Phase 0")
    assert sum(r["sav"] for r in rows) == pytest.approx(v.F["sav"], rel=0.01, abs=1)
    assert all(r["acts"] and r["deps"] for r in rows)
    named = [a for r in rows for a in r["acts"] if a.startswith("#")]
    assert named and all(int(a[1:].split()[0]) in v.strat for a in named)
    disc = [d for d, _ in v.approvals()]
    assert "M&V lead" in disc and "Facility manager / owner" in disc
    if v.safe_missing():
        assert v.approvals()[0][0] == "Controls engineer"
    fa = dict((k, val) for k, val, _ in v.fin_assumptions())
    assert {"Tariff source", "Discount rate", "Analysis period", "Platform fee", "Grid emission factor",
            "Capital costs"} <= set(fa)
    text = str(v.conclusion())
    assert f"<b>{R['overall']:g}/100</b>" in text and "complian" not in text.lower()


def test_verification_and_evidence_registers(db, site):
    v, _, x = _view(db, site)
    ver = v.verification_rows()
    assert len(ver) == len(x["gap_rows"]) and ver
    assert all(r["result"] == "Not tested" or r["result"] for r in ver)
    assert all(r["procedure"] and r["evidence"] for r in ver)
    ev = v.evidence_rows()
    assert [r["eid"] for r in ev] == [f"E-{i:03d}" for i in range(1, len(ev) + 1)]


def test_partial_data_building_is_not_quantified(client):
    """A building without bills: no savings figure is invented, both reports say NOT QUANTIFIED and still validate."""
    r = client.post(f"{API}/buildings", json={"name": "Partial Data House"})
    assert r.status_code == 201, r.text
    bid = r.json()["id"]
    run = client.post(f"{API}/buildings/{bid}/analysis/airah", json={}).json()
    assert run["status"] == "succeeded", run
    pair = _pair(client, bid)
    for rep in (pair["executive"], pair["detailed_gap"]):
        assert rep["status"] == "ready" and rep["validation_status"] != "failed", rep["validation"]
        assert rep["kpis"]["quantified"] is False
        html = client.get(f"{API}/reports/{rep['id']}/download", params={"format": "html"}).text
        assert NOT_QUANTIFIED in html
    assert pair["executive"]["kpis"] == pair["detailed_gap"]["kpis"]
