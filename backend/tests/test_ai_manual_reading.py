"""The local model reading a BMS manual (Ollama test double). The reading goes topic by topic; every fact it returns is
checked in code (quote found in the excerpt, quote contains the value, field asked for, a value actually stated), and a
bad fact is dropped on its own instead of throwing away the good ones. Progress is recorded on the document."""
from __future__ import annotations

import re
import uuid

import pytest
from ollama_double import schema_title
from sqlalchemy import select

from app.models import BuildingDocument, ExtractedDocumentData
from app.services import ai_extraction

API = "/api/v1"
MANUAL = ("Picadily Tower\n133 Castleraegh Street Sydney\n\n"
          "Variable air volume air handling units serve Level 7 to Level 31. The air handling units are started and "
          "stopped from their time schedules, set to run the units from 7:00am to 6:00pm (adj.).\n\n"
          "The Building Management System (BMS) installed for this project is a Johnson Controls Metasys System.\n")


def _fact(cid: str, field: str, value: str, quote: str, unit: str = "") -> dict:
    return {"field": field, "value": value, "unit": unit, "evidence": [{"chunk_id": cid, "quote": quote}]}


def _answer(body: dict) -> dict:
    title = schema_title(body)
    if title == "EquipmentResponse":
        return {"equipment": []}
    user = next(m["content"] for m in body["messages"] if m["role"] == "user")
    cid = re.search(r"\[chunk_id=([0-9a-f-]+)\]", user).group(1)
    topic = re.search(r"Topic: (.+)", user).group(1)
    if topic.startswith("Address"):
        return {"facts": [
            _fact(cid, "address", "133 Castleraegh Street Sydney", "133 Castleraegh Street Sydney"),
            _fact(cid, "floors", "Level 7 to Level 31", "serve Level 7 to Level 31"),
            _fact(cid, "floor_area", "Not stated", "Picadily Tower 133 Castleraegh"),           # no value: dropped
            _fact(cid, "occupancy", "tenants fill every floor", "tenants occupy all floors daily"),  # quote not in text
        ]}
    if topic.startswith("Operating"):
        return {"facts": [_fact(cid, "operating_hours", "7:00am to 6:00pm", "run the units from 7:00am to 6:00pm")]}
    return {"facts": [
        _fact(cid, "bms_platform", "Metasys", "a Johnson Controls Metasys System"),
        _fact(cid, "address", "133 Castleraegh Street Sydney", "133 Castleraegh Street Sydney"),   # not asked here
    ]}


@pytest.fixture(scope="module")
def manual_doc_id(client):
    """The manual, uploaded while AI is off (as in the findings tests), so no background reading races the test."""
    bid = client.post(f"{API}/buildings", json={"name": "Manual reading tower", "basis": "AIRAH"}).json()["id"]
    r = client.post(f"{API}/buildings/{bid}/documents", data={"kind": "functional_description"},
                    files=[("files", ("Functional description.txt", MANUAL.encode(), "text/plain"))])
    assert r.status_code == 202, r.text
    from app.core.database import session_factory
    with session_factory()() as s:
        return s.scalars(select(BuildingDocument).where(BuildingDocument.building_id == uuid.UUID(bid))).first().id


def test_manual_is_read_topic_by_topic_and_bad_facts_are_dropped_alone(db, manual_doc_id, fake_ollama):
    doc = db.get(BuildingDocument, manual_doc_id)
    fake_ollama.chat_fn = _answer

    out = ai_extraction.run_for_document(db, doc.id)
    db.commit()

    facts = {f.field: f for f in db.scalars(select(ExtractedDocumentData).where(
        ExtractedDocumentData.document_id == doc.id, ExtractedDocumentData.method == "ai:building_info"))}
    assert set(facts) == {"address", "floors", "operating_hours", "bms_platform"}
    assert all(f.verification_status == "unverified" and f.confidence == "inferred" and f.quote for f in facts.values())
    assert facts["operating_hours"].value == "7:00am to 6:00pm" and "run the units from" in facts["operating_hours"].quote

    assert out["status"] == "done" and out["facts_done"] is True and out["facts"] == 4 and out["phase"] == "finished"
    why = " | ".join(out["dropped"])
    assert "no value stated" in why and "not in excerpt" in why and "not asked for" in why
    # one call per topic: a dropped fact does not trigger a retry of the whole answer
    assert len([c for c in fake_ollama.calls if schema_title(c) == "BuildingInfoResponse"]) == 3
    assert "Not stated" not in {f.value for f in facts.values()}


def test_a_phrase_filed_under_the_wrong_field_is_dropped(db, manual_doc_id, fake_ollama):
    """A small model listed 'outside air' (from a night-purge sentence) as an energy source."""
    doc = db.get(BuildingDocument, manual_doc_id)

    def answer(body: dict) -> dict:
        if schema_title(body) != "BuildingInfoResponse":
            return {"equipment": []}
        user = next(m["content"] for m in body["messages"] if m["role"] == "user")
        cid = re.search(r"\[chunk_id=([0-9a-f-]+)\]", user).group(1)
        if re.search(r"Topic: Operating", user):
            return {"facts": [_fact(cid, "energy_sources", "outside air", "run the units from 7:00am to 6:00pm"),
                              _fact(cid, "energy_sources", "electricity", "Johnson Controls Metasys System")]}
        return {"facts": []}

    fake_ollama.chat_fn = answer
    out = ai_extraction.run_for_document(db, doc.id)
    stored = [f.value for f in db.scalars(select(ExtractedDocumentData).where(
        ExtractedDocumentData.document_id == doc.id, ExtractedDocumentData.field == "energy_sources",
        ExtractedDocumentData.method == "ai:building_info"))]
    assert "outside air" not in stored
    assert any("not a fuel or utility" in d for d in out["dropped"])


def test_optional_equipment_reading_gives_way_to_a_document_that_is_waiting(db, manual_doc_id, fake_ollama, monkeypatch):
    """The facts are read in full; the slow optional equipment pass pauses when another document is queued, and is
    queued again (not dropped) so it runs once that document is read."""
    import app.workers.tasks as tasks
    doc = db.get(BuildingDocument, manual_doc_id)
    fake_ollama.chat_fn = _answer
    monkeypatch.setattr(tasks, "ai_job_waiting", lambda max_priority: True)
    queued: list[tuple] = []
    monkeypatch.setattr(tasks, "dispatch_background", lambda task, *a: queued.append((task.name, a)))

    out = ai_extraction.run_for_document(db, doc.id)

    assert out["facts_done"] is True and out["facts"] == 4
    assert not [c for c in fake_ollama.calls if schema_title(c) == "EquipmentResponse"]
    assert out["status"] == "queued" and out["phase"] == "equipment"
    assert queued == [("bvd.extract_equipment", (str(doc.id),))]

    # the other document has been read: the resumed pass runs the equipment and finishes, keeping the facts
    monkeypatch.setattr(tasks, "ai_job_waiting", lambda max_priority: False)
    out = ai_extraction.resume_equipment(db, doc.id)
    assert out["status"] in ("done", "partial") and out["phase"] == "finished" and out["facts"] == 4
    assert [c for c in fake_ollama.calls if schema_title(c) == "EquipmentResponse"]


def test_reading_without_a_model_does_not_make_the_page_wait(db, manual_doc_id, fake_ollama):
    doc = db.get(BuildingDocument, manual_doc_id)
    fake_ollama.down = True
    from app.ai import registry
    registry.clear_cache()
    out = ai_extraction.run_for_document(db, doc.id)
    assert out["status"] == "unavailable" and out["facts_done"] is True and out["reason"]
