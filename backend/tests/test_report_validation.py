"""Report validation: a generated report passes, every tampering with the stored HTML is caught by its check, approval is
refused while a critical check fails, executive and detailed reports must share the analysis version, and the AI
narrative blocks only carry engine figures (Ollama test double)."""
from __future__ import annotations

import json
import re
import uuid

import pytest
from ollama_double import EMBED, schema_title

from app.models import AnalysisRun, GeneratedReport
from app.reports import narrative, validation
from app.services.quantification import NOT_QUANTIFIED
from app.services.storage import get_storage

API = "/api/v1"


@pytest.fixture(scope="module")
def site(client):
    r = client.post(f"{API}/demo")
    assert r.status_code == 201, r.text
    b = r.json()
    out = client.post(f"{API}/buildings/{b['id']}/analysis/complete", json={}).json()
    runs = {x["framework"]: x for x in out["runs"]}
    assert set(runs) == {"AIRAH", "G36"} and all(x["status"] == "succeeded" for x in runs.values())
    return {"id": b["id"], "name": b["name"], "runs": runs}


def _generate(client, bid: str, kind: str, framework: str = "airah") -> dict:
    r = client.post(f"{API}/buildings/{bid}/reports/{kind}", json={"framework": framework, "formats": ["html"]})
    assert r.status_code == 201, r.text
    rep = r.json()
    assert rep["status"] == "ready", rep
    return rep


def _stored(db, rid: str) -> tuple[GeneratedReport, str]:
    rep = db.get(GeneratedReport, uuid.UUID(rid))
    return rep, get_storage().get(rep.html_key).decode("utf-8")


def _edit_block(html: str, fn) -> str:
    block = validation.read_block(html)
    fn(block)
    return re.sub(r'<script type="application/json" id="bvd-report-data">.*?</script>',
                  lambda _: validation.data_block(block), html, count=1, flags=re.S)


def _insert(html: str, fragment: str) -> str:
    return re.sub(r"(<body[^>]*>)", lambda m: m.group(1) + fragment, html, count=1)


# ---------------------------------------------------------------- validation checks

def test_generated_report_passes_critical_checks(client, site):
    rep = _generate(client, site["id"], "executive")
    v = rep["validation"]
    assert rep["validation_status"] in ("passed", "warnings") and v["failed"] == []
    assert {c["id"] for c in v["checks"]} >= {"data_block", "building", "framework", "same_building", "scores", "savings",
                                              "missing_labelled", "documents", "citations", "finding_refs", "unverified",
                                              "compliance"}
    assert all(c["ok"] for c in v["checks"])


def _bump(key: str, by: float):
    def f(b: dict) -> None:
        b["runs"][0][key] = (b["runs"][0][key] or 0) + by
    return f


TAMPER = {
    "score changed": (lambda h: _edit_block(h, _bump("overall", 1)), "scores"),
    "sub-score changed": (lambda h: _edit_block(h, lambda b: b["runs"][0]["scores"].update(
        {k: v + 5 for k, v in b["runs"][0]["scores"].items()})), "scores"),
    "savings changed": (lambda h: _edit_block(h, _bump("annual_savings", 5000)), "savings"),
    "other building id": (lambda h: _edit_block(h, lambda b: b.update(building_id=str(uuid.uuid4()))), "building"),
    "framework swapped": (lambda h: _edit_block(h, lambda b: b.update(framework="G36")), "framework"),
    "unknown run": (lambda h: _edit_block(h, lambda b: b["runs"][0].update(run_id=str(uuid.uuid4()))), "same_building"),
    "foreign document": (lambda h: _edit_block(h, lambda b: b["documents"].append(
        {"id": str(uuid.uuid4()), "name": "other-building.pdf", "sha256": "0" * 64})), "documents"),
    "finding not in database": (lambda h: _edit_block(h, lambda b: b["findings"].append(str(uuid.uuid4()))), "citations"),
    "compliance claim": (lambda h: _insert(h, "<p>The building is fully compliant with AIRAH DA28.</p>"), "compliance"),
    "data block removed": (lambda h: re.sub(r'<script type="application/json".*?</script>', "", h, flags=re.S),
                           "data_block"),
    "not quantified, label removed": (lambda h: _edit_block(h, lambda b: b["runs"][0].update(quantified=False))
                                      .replace(NOT_QUANTIFIED, "n/a"), "missing_labelled"),
}


@pytest.mark.parametrize("case", list(TAMPER))
def test_tampering_is_caught(client, db, site, case):
    rep_json = next((r for r in client.get(f"{API}/buildings/{site['id']}/reports").json()
                     if r["kind"] == "executive" and r["framework"] == "AIRAH"), None) or \
        _generate(client, site["id"], "executive")
    rep, html = _stored(db, rep_json["id"])
    assert validation.run(db, rep, html)["failed"] == []
    tamper, check = TAMPER[case]
    res = validation.run(db, rep, tamper(html))
    assert res["status"] == "failed" and check in res["failed"], res["failed"]


def test_unverified_points_must_be_labelled(client, db, site):
    run = db.get(AnalysisRun, uuid.UUID(site["runs"]["AIRAH"]["id"]))
    from app.engines import evidence_status as ev
    assert (run.evidence or {}).get("points", {}).get(ev.MAPPED_UNVERIFIED, 0) > 0  # the demo has auto-mapped points
    rep, html = _stored(db, _generate(client, site["id"], "executive")["id"])
    label = ev.LABEL[ev.MAPPED_UNVERIFIED]
    stripped = re.sub(re.escape(label), "listed", html, flags=re.I)
    assert "unverified" in validation.run(db, rep, stripped)["failed"]


def test_compliance_sentence_with_negation_is_allowed():
    assert validation.compliance_claims("This report does not claim compliance with Guideline 36.") == []
    assert validation.compliance_claims("The system is certified. Points are listed.") == ["The system is certified."]


def test_data_block_cannot_close_the_script():
    blk = validation.data_block({"building_name": "</script><script>alert(1)</script>"})
    assert "</script><script>" not in blk[:-len("</script>")]
    assert validation.read_block(blk)["building_name"] == "</script><script>alert(1)</script>"


# ---------------------------------------------------------------- approval

def test_approve_refused_while_a_critical_check_fails(client, db, site):
    rep_json = _generate(client, site["id"], "detailed-gap-analysis")
    rep, html = _stored(db, rep_json["id"])
    st = get_storage()
    st.put(rep.html_key, _edit_block(html, _bump("overall", 7)).encode("utf-8"), "text/html; charset=utf-8")
    try:
        r = client.post(f"{API}/reports/{rep_json['id']}/approve")
        assert r.status_code == 409, r.text
        e = r.json()["error"]
        assert e["code"] == "validation_failed" and "scores" in e["details"]["failed"]
        assert client.get(f"{API}/reports/{rep_json['id']}").json()["approved_at"] is None
    finally:
        st.put(rep.html_key, html.encode("utf-8"), "text/html; charset=utf-8")
    r = client.post(f"{API}/reports/{rep_json['id']}/approve")
    assert r.status_code == 200, r.text
    assert r.json()["approved_at"] and r.json()["validation_status"] in ("passed", "warnings")
    audit = client.get(f"{API}/buildings/{site['id']}/audit").json()
    items = audit["items"] if isinstance(audit, dict) else audit
    assert any(a["action"] == "approve" and a["entity_id"] == rep_json["id"] for a in items)


def test_executive_and_detailed_must_share_the_analysis_version(client, db, site):
    ex = _generate(client, site["id"], "executive", "ashrae-g36")
    det = _generate(client, site["id"], "detailed-gap-analysis", "ashrae-g36")
    v = client.post(f"{API}/reports/{ex['id']}/validate").json()["validation"]
    assert next(c for c in v["checks"] if c["id"] == "same_version")["ok"]
    row = db.get(GeneratedReport, uuid.UUID(det["id"]))
    original = row.data_version
    row.data_version = "0" * 64
    db.commit()
    try:
        r = client.post(f"{API}/reports/{ex['id']}/validate").json()
        assert r["validation_status"] == "failed" and r["validation"]["failed"] == ["same_version"]
        assert client.post(f"{API}/reports/{ex['id']}/approve").status_code == 409
    finally:
        row.data_version = original
        db.commit()
    assert client.post(f"{API}/reports/{ex['id']}/validate").json()["validation_status"] != "failed"


def test_overview_keeps_frameworks_separate(client, db, site):
    r = client.post(f"{API}/buildings/{site['id']}/reports/overview", json={"formats": ["html"]})
    assert r.status_code == 201, r.text
    rep = r.json()
    assert rep["status"] == "ready" and rep["framework"] == "BOTH" and rep["kind"] == "overview"
    assert rep["validation_status"] != "failed" and len(rep["run_ids"]) == 2
    _, html = _stored(db, rep["id"])
    block = validation.read_block(html)
    assert sorted(x["framework"] for x in block["runs"]) == ["AIRAH", "G36"]
    assert {x["overall"] for x in block["runs"]} == {site["runs"]["AIRAH"]["overall"], site["runs"]["G36"]["overall"]}


# ---------------------------------------------------------------- AI narrative blocks (test double)

VALUES = {"overall_score": "54/100", "annual_savings": "£98.7k", "critical_gaps": "2"}


def _para(text: str) -> dict:
    return {"paragraphs": [{"heading": "Summary", "text": text, "evidence": []}]}


def _draft(db, site, framework: str = "AIRAH"):
    return narrative.draft(db, task="executive_writing", building_id=uuid.UUID(site["id"]), building_name=site["name"],
                           framework=framework, run_id=uuid.UUID(site["runs"][framework]["id"]), values=VALUES,
                           descriptions={"overall_score": "overall score"}, gaps=["[High] OEH #3: reset (MISSING)"],
                           query="savings priorities")


def test_narrative_numbers_are_refused_and_placeholders_filled(db, site, fake_ollama):
    drafts = iter([_para("The building could save 98,700 a year with 2 critical gaps."),
                   _para("The overall score is {overall_score} and savings of {annual_savings} are identified.")])

    def answer(body: dict) -> dict:
        if schema_title(body) == "ReviewResponse":
            return {"consistent": True, "issues": []}
        return next(drafts)
    fake_ollama.chat_fn = answer
    blk = _draft(db, site)
    assert blk.status == "ok", blk.reason
    html = blk.paragraphs[0]["html"]
    assert "<b>54/100</b>" in str(html) and "<b>£98.7k</b>" in str(html)
    narr = [c for c in fake_ollama.calls if schema_title(c) == "NarrativeResponse"]
    assert len(narr) == 2 and "write figures only as placeholders" in json.dumps(narr[1]["messages"])


def test_narrative_unknown_placeholder_and_compliance_refused(db, site, fake_ollama):
    fake_ollama.chat_fn = lambda body: ({"consistent": True, "issues": []} if schema_title(body) == "ReviewResponse"
                                        else _para("Savings of {made_up_value} make the building fully compliant."))
    blk = _draft(db, site)
    assert blk.status == "not_generated"
    msgs = json.dumps([c["messages"] for c in fake_ollama.calls])
    assert "unknown placeholder {made_up_value}" in msgs and "do not claim compliance" in msgs


def test_quality_review_critical_issue_drops_the_block(db, site, fake_ollama):
    fake_ollama.chat_fn = lambda body: (
        {"consistent": False, "issues": [{"severity": "critical", "description": "The savings contradict the facts"}]}
        if schema_title(body) == "ReviewResponse" else _para("The overall score is {overall_score}."))
    blk = _draft(db, site)
    assert blk.status == "not_generated" and "Quality review found critical issues" in blk.reason
    assert blk.paragraphs == []


def test_narrative_not_generated_without_a_chat_model(db, site, fake_ollama):
    fake_ollama.models = [EMBED]
    from app.ai import registry
    registry.clear_cache()
    blk = _draft(db, site)
    assert blk.status == "not_generated" and blk.reason and not fake_ollama.calls


def test_report_carries_the_ai_narrative_and_still_validates(client, db, site, fake_ollama):
    fake_ollama.chat_fn = lambda body: ({"consistent": True, "issues": []} if schema_title(body) == "ReviewResponse"
                                        else _para("The overall score is {overall_score}; see the gap register."))
    rep = _generate(client, site["id"], "executive")
    assert rep["validation_status"] != "failed"
    row, html = _stored(db, rep["id"])
    blk = row.narratives["executive_summary"]
    assert blk["status"] == "ok" and blk["model"] == "qwen3.5:27b"
    overall = site["runs"]["AIRAH"]["overall"]
    assert f"The overall score is <b>{overall}/100</b>" in html


def test_quick_report_skips_the_model(client, db, site, fake_ollama):
    r = client.post(f"{API}/buildings/{site['id']}/reports/executive",
                    json={"framework": "airah", "formats": ["html"], "ai_summary": False})
    assert r.status_code == 201, r.text
    rep = r.json()
    assert rep["status"] == "ready" and rep["validation_status"] != "failed"
    row, _ = _stored(db, rep["id"])
    blk = row.narratives["executive_summary"]
    assert blk["status"] == "not_generated" and "without the AI summary" in blk["reason"]
    assert not fake_ollama.calls
