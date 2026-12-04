"""AI findings enrichment of a run (Ollama test double): grounded findings are stored with their citations and with the
status and severity set by the rules; findings that name invented points are rejected and nothing is stored; the run
records the progress. Also the G36 requirements workbook importer (the embedded catalogue stays the default)."""
from __future__ import annotations

import io
import re
import uuid

import pytest
from ollama_double import schema_title

from app.models import AiFinding, AnalysisRun, FindingEvidence
from app.services import findings_service

API = "/api/v1"
FD = ("Sequence of operation\n\n"
      "The supply air temperature setpoint is reset from zone cooling demand. The chilled water valve modulates to hold "
      "the supply air temperature. Fans run to the occupancy schedule with an optimum start.\n\n"
      "The outside air damper opens to the minimum position when occupied and economiser mode uses outside air for "
      "free cooling when conditions allow.\n")


@pytest.fixture(scope="module")
def run(client):
    bid = client.post(f"{API}/buildings", json={"name": "Findings tower", "basis": "AIRAH"}).json()["id"]
    r = client.post(f"{API}/buildings/{bid}/documents", data={"kind": "functional_description"},
                    files=[("files", ("Sequence of operation.txt", FD.encode(), "text/plain"))])
    assert r.status_code == 202, r.text
    out = client.post(f"{API}/buildings/{bid}/analysis/airah", json={}).json()
    assert out["status"] == "succeeded" and out["ai_status"] == "unavailable"  # AI is off while the run is created
    return {"building": bid, "run": out["id"]}


def _finding(body: dict, **over) -> dict:
    user = next(m["content"] for m in body["messages"] if m["role"] == "user")
    cid, line = re.search(r"\[chunk_id=([0-9a-f-]+)\][^\n]*\n([^\n]+)", user).groups()
    ref = re.search(r"Strategy: (OEH #\d+)", user).group(1)
    f = {"framework": "AIRAH", "requirement_reference": ref, "finding_title": "Sequence describes the strategy only in outline",
         "expected_condition": "A documented sequence with guards and a commissioning test",
         "actual_condition": "The functional description mentions the control intent without limits",
         "gap_description": "The sequence lacks the guard and fallback behaviour", "severity": "Low", "priority": "Long term",
         "evidence": [{"chunk_id": cid, "quote": " ".join(line.split()[:6])}], "confidence": 0.6,
         "verification_status": "VERIFIED", "recommended_action": "Document the sequence with limits and fallbacks",
         "verification_method": "Review the functional description with the controls contractor", "points_referenced": []}
    return {"findings": [f | over]}


def test_grounded_findings_are_stored_with_rule_status_and_severity(client, db, run, fake_ollama, monkeypatch):
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings(), "ai_max_targets", 3)
    fake_ollama.chat_fn = lambda body: _finding(body) if schema_title(body) == "FindingsResponse" else {}
    rid = uuid.UUID(run["run"])
    outcome = findings_service.enrich(db, rid)
    db.commit()
    ar = db.get(AnalysisRun, rid)
    s = ar.ai_summary
    assert outcome == "done", s
    assert s["targets"] == 3 and s["done"] == 3 and s["findings"] >= 1 and s["errors"] == []
    rows = findings_service.findings(db, ar)
    assert rows and all(r.building_id == ar.building_id and r.framework == "AIRAH" for r in rows)
    for r in rows:
        # the model claimed VERIFIED; with no verified points the rules cap it, and the severity is the rule's
        assert r.verification_status != "VERIFIED" and r.validation_status == "downgraded"
        assert r.rule and r.rule_severity and r.priority
        ev = db.query(FindingEvidence).filter(FindingEvidence.finding_id == r.id).all()
        assert ev and ev[0].document_name == "Sequence of operation.txt" and ev[0].quote in FD
    api = client.get(f"{API}/analysis/{run['run']}/findings").json()
    assert {f["finding_id"] for f in api} == {r.finding_id for r in rows}
    summary = client.get(f"{API}/buildings/{run['building']}/findings/summary").json()
    assert summary["AIRAH"]["findings"] == len(rows)


def test_findings_naming_invented_points_are_rejected(db, run, fake_ollama, monkeypatch):
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings(), "ai_max_targets", 2)
    fake_ollama.chat_fn = lambda body: (_finding(body, points_referenced=["AI-INVENTED-99"])
                                        if schema_title(body) == "FindingsResponse" else {})
    rid = uuid.UUID(run["run"])
    assert findings_service.enrich(db, rid) == "partial"
    db.commit()
    ar = db.get(AnalysisRun, rid)
    assert ar.ai_summary["rejected"] == 2 and ar.ai_summary["findings"] == 0
    assert db.query(AiFinding).filter(AiFinding.run_id == rid).count() == 0  # the earlier findings were replaced
    assert len([c for c in fake_ollama.calls if schema_title(c) == "FindingsResponse"]) == 2 * 3  # 3 attempts each


def test_enrichment_without_a_model_is_recorded(db, run, fake_ollama):
    fake_ollama.down = True
    from app.ai import registry
    registry.clear_cache()
    rid = uuid.UUID(run["run"])
    assert findings_service.enrich(db, rid) == "unavailable"
    assert "not reachable" in db.get(AnalysisRun, rid).ai_summary["reason"].lower() or \
        db.get(AnalysisRun, rid).ai_summary["reason"]


def test_enrich_endpoint_refuses_while_running(client, db, run, fake_ollama):
    ar = db.get(AnalysisRun, uuid.UUID(run["run"]))
    old = ar.ai_status
    ar.ai_status = "running"
    db.commit()
    try:
        r = client.post(f"{API}/analysis/{run['run']}/findings/enrich")
        assert r.status_code == 409 and r.json()["error"]["code"] == "ai_running"
    finally:
        ar.ai_status = old
        db.commit()


# ---------------------------------------------------------------- G36 requirements workbook

def _requirements_xlsx() -> bytes:
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Requirements"
    ws.append(["Project G36 requirements"])
    ws.append(["Clause", "Requirement", "Equipment", "Points"])
    ws.append(["G36 5.16.2", "Supply air temperature reset", "AHU", "SAT, OAT"])
    ws.append(["5.16.3", "Duct static pressure reset", "AHU", "DSP"])
    ws.append(["5.16.2", "Duplicate row is ignored", "AHU", ""])
    ws.append(["", "Row without a clause is skipped", "", ""])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_requirements_workbook_import_and_default_catalogue(client):
    bid = client.post(f"{API}/buildings", json={"name": "Requirements tower", "basis": "G36"}).json()["id"]
    r = client.post(f"{API}/buildings/{bid}/documents", data={"kind": "reference_standard"},
                    files=[("files", ("G36 requirements.xlsx", _requirements_xlsx(), "application/octet-stream"))])
    did = r.json()["documents"][0]["id"]
    sets = f"{API}/buildings/{bid}/requirement-sets"
    assert client.get(sets).json() == []  # the embedded catalogue is the default
    imp = client.post(f"{sets}/ashrae-g36", json={"document_id": did})
    assert imp.status_code == 201, imp.text
    rs = imp.json()
    assert rs["active"] and rs["n_items"] == 2 and rs["sheet"] == "Requirements" and rs["version"] == 1
    items = {i["ref"]: i for i in rs["items"]}
    assert set(items) == {"5.16.2", "5.16.3"}
    assert items["5.16.2"]["points"] == ["SAT", "OAT"] and items["5.16.2"]["section"] == "5.16"
    assert items["5.16.2"]["title"] == "Supply air temperature reset"
    off = client.post(f"{sets}/{rs['id']}/deactivate")
    assert off.status_code == 200 and off.json()["active"] is False
    on = client.post(f"{sets}/{rs['id']}/activate")
    assert on.status_code == 200 and on.json()["active"] is True
    assert client.post(f"{sets}/ashrae-g36", json={"document_id": did}).json()["version"] == 2
    assert [s["active"] for s in client.get(sets).json()] == [True, False]  # one active set per framework
    other = client.post(f"{API}/buildings", json={"name": "Other tower"}).json()["id"]
    assert client.post(f"{API}/buildings/{other}/requirement-sets/ashrae-g36",
                       json={"document_id": did}).status_code == 404


def test_requirements_parser_needs_reference_and_requirement_columns():
    from app.services.requirements_service import parse_rows
    assert parse_rows([["Name", "Value"], ["a", "b"]], "G36") == []
    items = parse_rows([["Ref", "Description", "Type"], ["S1", "Night purge", "Sequence"]], "AIRAH")
    assert items == [{"ref": "S1", "section": "", "section_name": "", "title": "Night purge", "text": "", "type": "Sequence",
                      "equipment": [], "points": []}]
