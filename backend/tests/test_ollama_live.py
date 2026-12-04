"""Live checks against a running Ollama with the configured models. Not part of the default run:

    pytest -m ollama

Skipped when Ollama is not reachable or has no usable chat/embedding model. They check that the real model's answers
pass the same schema, citation and placeholder checks as the test double's; they do not judge answer quality."""
from __future__ import annotations

import uuid

import pytest

pytestmark = pytest.mark.ollama
API = "/api/v1"
FD = ("Sequence of operation for AHU-1\n\n"
      "The supply air temperature setpoint is reset between 13 and 18 degrees based on zone cooling requests "
      "(trim and respond).\n\n"
      "The supply fan speed is modulated to hold the duct static pressure setpoint, which is reset by damper position.\n")


@pytest.fixture
def live(monkeypatch, migrated_db):
    import os

    from app.ai import client as ai_client
    from app.ai import registry
    from app.core.config import get_settings
    s = get_settings()
    monkeypatch.setattr(s, "ai_enabled", True)
    for env, attr in (("OLLAMA_BASE_URL", "ollama_base_url"), ("OLLAMA_MODEL", "ollama_model"),
                      ("OLLAMA_FALLBACK_MODEL", "ollama_fallback_model"),
                      ("OLLAMA_EMBEDDING_MODEL", "ollama_embedding_model")):
        if os.environ.get(env):
            monkeypatch.setattr(s, attr, os.environ[env])
    ai_client.set_transport(None)
    st = registry.status(refresh=True)
    if not st.reachable or not st.chat_available:
        pytest.skip(f"Ollama not usable: {st.reason}")
    yield st
    registry.clear_cache()


def test_embedding_dimension(live):
    if not live.embedding_available:
        pytest.skip("embedding model not installed")
    from app.ai.client import OllamaClient
    from app.models.intelligence import EMBEDDING_DIM
    v = OllamaClient().embed(live.embedding_model, [FD])[0]
    assert len(v) == EMBEDDING_DIM


def test_classification_is_schema_valid(db, live):
    from app.ai import structured
    from app.ai.schemas import ClassificationResponse
    gen = structured.generate(db, "classification", ClassificationResponse,
                              {"filename": "AHU-1 sequence.txt", "rule_guess": "functional_description", "evidence": FD})
    assert gen.ok, gen.error
    assert gen.data.kind and 0 <= gen.data.confidence <= 1


def test_chat_answer_is_grounded(client, live):
    bid = client.post(f"{API}/buildings", json={"name": f"Live tower {uuid.uuid4().hex[:6]}"}).json()["id"]
    r = client.post(f"{API}/buildings/{bid}/documents", data={"kind": "functional_description"},
                    files=[("files", ("AHU-1 sequence.txt", FD.encode(), "text/plain"))])
    assert r.status_code == 202
    try:
        a = client.post(f"{API}/ai/chat", json={"building_id": bid, "question": "How is the supply air temperature reset?"})
        assert a.status_code == 200, a.text
        a = a.json()
        assert a["insufficient_evidence"] or a["citations"]
        for c in a["citations"]:
            assert c["document_name"] == "AHU-1 sequence.txt" and c["quote"]
    finally:
        client.delete(f"{API}/buildings/{bid}")
