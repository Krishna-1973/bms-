"""/api/v1/ai: status and models without internal addresses, building-scoped questions with checked citations (Ollama
test double), the 503 when no model is available, and data that survives an application restart."""
from __future__ import annotations

import uuid

import pytest
from ollama_double import EMBED, FALLBACK, PRIMARY
from sqlalchemy import select

from app.models import DocumentChunk

API = "/api/v1"
FD = ("Sequence of operation for AHU-1\n\n"
      "The supply air temperature setpoint is reset between 13 and 18 degrees based on zone cooling requests.\n\n"
      "The supply fan speed is modulated to hold the duct static pressure setpoint.\n")


@pytest.fixture(scope="module")
def pair(client):
    """Two buildings, each with one indexed functional description (read while AI is off)."""
    out = {}
    for name in ("Chat tower A", "Chat tower B"):
        bid = client.post(f"{API}/buildings", json={"name": name}).json()["id"]
        r = client.post(f"{API}/buildings/{bid}/documents", data={"kind": "functional_description"},
                        files=[("files", (f"{name}.txt", FD.replace("AHU-1", f"AHU-{name[-1]}").encode(), "text/plain"))])
        assert r.status_code == 202, r.text
        out[name[-1]] = {"id": bid, "doc": r.json()["documents"][0]["id"]}
    return out


def _chunk(db, bid: str) -> DocumentChunk:
    return db.scalars(select(DocumentChunk).where(DocumentChunk.building_id == uuid.UUID(bid),
                                                  DocumentChunk.text.contains("supply air temperature"))).first()


def test_status_and_models_hide_the_server_address(client, fake_ollama, pair):
    st = client.get(f"{API}/ai/status", params={"refresh": True, "building_id": pair["A"]["id"]}).json()
    assert "base_url" not in st and "installed" not in st
    assert st["enabled"] and st["chat_model"] == PRIMARY and st["embedding_available"]
    assert st["building"]["chunks"] >= 1 and "prompt_versions" in st
    m = client.get(f"{API}/ai/models", params={"refresh": True}).json()
    assert m["configured"] == {"primary": PRIMARY, "fallback": FALLBACK, "embedding": EMBED}
    assert m["selected"] == {"chat": PRIMARY, "embedding": EMBED}
    fake_ollama.models = [FALLBACK]
    m = client.get(f"{API}/ai/models", params={"refresh": True}).json()
    assert m["selected"] == {"chat": FALLBACK, "embedding": None}


def test_chat_answer_cites_this_buildings_document(client, db, fake_ollama, pair):
    ch = _chunk(db, pair["A"]["id"])
    fake_ollama.reply({"answer": "The supply air temperature setpoint is reset from zone cooling requests.",
                       "citations": [{"chunk_id": str(ch.id), "quote": "reset between 13 and 18 degrees"}],
                       "insufficient_evidence": False})
    r = client.post(f"{API}/ai/chat", json={"building_id": pair["A"]["id"], "question": "How is the supply air temperature reset?"})
    assert r.status_code == 200, r.text
    a = r.json()
    assert a["insufficient_evidence"] is False and a["model"] == PRIMARY
    c = a["citations"][0]
    assert c["chunk_id"] == str(ch.id) and c["document_name"] == "Chat tower A.txt"
    assert all(p["document_id"] == pair["A"]["doc"] for p in a["passages"])


def test_chat_refuses_citations_from_another_building(client, db, fake_ollama, pair):
    other = _chunk(db, pair["B"]["id"])
    bad = {"answer": "AHU-B resets the supply air temperature.", "insufficient_evidence": False,
           "citations": [{"chunk_id": str(other.id), "quote": "reset between 13 and 18 degrees"}]}
    fake_ollama.reply(bad, bad, bad)
    r = client.post(f"{API}/ai/chat", json={"building_id": pair["A"]["id"], "question": "How is the supply air temperature reset?"})
    a = r.json()
    assert r.status_code == 200 and a["insufficient_evidence"] is True and a["citations"] == []
    assert "rejected" in a["answer"] and len(fake_ollama.calls) == 3
    assert a["passages"] and all(p["document_id"] == pair["A"]["doc"] for p in a["passages"])


def test_chat_answer_without_citation_is_refused(client, fake_ollama, pair):
    fake_ollama.reply(*[{"answer": "It is reset by requests.", "citations": [], "insufficient_evidence": False}] * 3)
    a = client.post(f"{API}/ai/chat", json={"building_id": pair["A"]["id"],
                                            "question": "How is the supply air temperature reset?"}).json()
    assert a["insufficient_evidence"] is True
    assert "at least one citation" in str(fake_ollama.calls[1]["messages"])


def test_chat_without_matching_evidence_does_not_call_the_model(client, fake_ollama, pair):
    a = client.post(f"{API}/ai/chat", json={"building_id": pair["A"]["id"], "question": "zebra giraffe quokka"}).json()
    assert a["insufficient_evidence"] is True and "No indexed evidence" in a["answer"] and not fake_ollama.calls


def test_chat_unavailable_is_503_without_internal_details(client, pair):
    r = client.post(f"{API}/ai/chat", json={"building_id": pair["A"]["id"],
                                            "question": "How is the supply air temperature reset?"})
    assert r.status_code == 503, r.text
    e = r.json()["error"]
    assert e["code"] == "ai_unavailable" and set(e["details"]["status"]) == {
        "enabled", "reachable", "primary_model", "fallback_model", "chat_model", "reason"}


def test_chat_input_validation(client, pair):
    assert client.post(f"{API}/ai/chat", json={"building_id": pair["A"]["id"], "question": "x"}).status_code == 422
    assert client.post(f"{API}/ai/chat", json={"building_id": pair["A"]["id"], "question": "valid question",
                                               "framework": "LEED"}).status_code == 422
    assert client.post(f"{API}/ai/chat", json={"building_id": str(uuid.uuid4()),
                                               "question": "valid question"}).status_code == 404


def test_data_survives_an_application_restart(client, pair):
    bid = pair["A"]["id"]
    before = client.get(f"{API}/buildings/{bid}/documents").json()
    from fastapi.testclient import TestClient

    from app.core.database import get_engine
    from app.main import app
    get_engine().dispose()
    with TestClient(app) as again:
        after = again.get(f"{API}/buildings/{bid}/documents").json()
        assert after == before and after
        doc = pair["A"]["doc"]
        assert again.get(f"{API}/documents/{doc}/chunks").json()["items"]
        assert again.get(f"{API}/buildings/{bid}/documents/{doc}/download").status_code == 200
