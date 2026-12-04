"""Groq as the chat model: requests, JSON answers, rate-limit waits and the fallback to the local model.
Groq is never called for real: a mock transport answers for api.groq.com and Ollama."""
from __future__ import annotations

import json

import httpx
import pytest
from pydantic import BaseModel

from app.ai import client as ai_client
from app.ai import registry, structured
from app.core.config import get_settings

LOCAL = "qwen-local:4b"
KEY = "test-groq-key-not-real"


class Answer(BaseModel):
    kind: str


class Fake:
    def __init__(self):
        self.groq: list[dict] = []
        self.ollama: list[dict] = []
        self.groq_replies: list[httpx.Response] = []

    def handler(self, req: httpx.Request) -> httpx.Response:
        if req.url.host == "api.groq.com":
            assert req.headers["authorization"] == f"Bearer {KEY}"
            self.groq.append(json.loads(req.content))
            if self.groq_replies:
                return self.groq_replies.pop(0)
            return httpx.Response(200, json={"model": "qwen/qwen3.8-27b", "usage": {"prompt_tokens": 10, "completion_tokens": 5},
                                             "choices": [{"message": {"role": "assistant", "content": '{"kind": "manual"}'}}]})
        if req.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": LOCAL}, {"name": "bge-m3"}]})
        if req.url.path == "/api/chat":
            self.ollama.append(json.loads(req.content))
            return httpx.Response(200, json={"model": LOCAL, "message": {"role": "assistant", "content": '{"kind": "local"}'},
                                             "prompt_eval_count": 3, "eval_count": 2})
        return httpx.Response(404)


@pytest.fixture
def groq(monkeypatch):
    s = get_settings()
    for k, v in {"ai_enabled": True, "ai_provider": "groq", "groq_api_key": KEY, "ollama_model": LOCAL,
                 "ollama_fallback_model": LOCAL, "ollama_embedding_model": "bge-m3", "ai_max_retries": 0,
                 "groq_max_wait_s": 5}.items():
        monkeypatch.setattr(s, k, v)
    monkeypatch.setattr(ai_client.time, "sleep", lambda _s: None)
    fake = Fake()
    ai_client.set_transport(httpx.MockTransport(fake.handler))
    yield fake
    ai_client.set_transport(None)


def _ask():
    return structured.generate(None, "classification", Answer, {"filename": "m.pdf", "rule_guess": "manual", "evidence": "x"})


def test_groq_answers_structured_calls_with_schema_and_no_thinking(groq):
    st = registry.status(refresh=True)
    assert st.provider == "groq" and st.chat_model == "qwen/qwen3.8-27b" and st.local_chat_model == LOCAL
    gen = _ask()
    assert gen.ok and gen.data.kind == "manual" and gen.model == "groq:qwen/qwen3.8-27b"
    body = groq.groq[0]
    assert body["model"] == "qwen/qwen3.8-27b" and body["reasoning_effort"] == "none"
    assert body["response_format"]["type"] == "json_schema" and body["max_completion_tokens"] > 0
    assert not groq.ollama


def test_rate_limit_waits_then_succeeds(groq):
    groq.groq_replies = [httpx.Response(429, headers={"retry-after": "2"})]
    gen = _ask()
    assert gen.ok and len(groq.groq) == 2 and not groq.ollama


def test_json_schema_refused_falls_back_to_json_object(groq):
    groq.groq_replies = [httpx.Response(400, text='{"error": "response_format json_schema is not supported"}')]
    gen = _ask()
    assert gen.ok
    second = groq.groq[1]
    assert second["response_format"] == {"type": "json_object"}
    assert "JSON Schema" in second["messages"][0]["content"]


@pytest.mark.parametrize("reply", [httpx.Response(401, text="invalid key"), httpx.Response(503, text="down"),
                                   httpx.Response(429, headers={"retry-after": "60"})])
def test_groq_failure_uses_the_local_model(groq, reply):
    groq.groq_replies = [reply]
    gen = _ask()
    assert gen.ok and gen.data.kind == "local" and gen.model == LOCAL
    assert groq.ollama and groq.ollama[0]["model"] == LOCAL


def test_without_a_key_everything_stays_local(groq, monkeypatch):
    monkeypatch.setattr(get_settings(), "groq_api_key", None)
    st = registry.status(refresh=True)
    assert st.provider == "ollama" and st.chat_model == LOCAL
    gen = _ask()
    assert gen.ok and gen.model == LOCAL and not groq.groq
