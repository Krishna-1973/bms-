"""TEST DOUBLE for the Ollama HTTP API (/api/tags, /api/chat, /api/embed), served through httpx.MockTransport.

It is not a language model: every chat answer is scripted by the test that uses it, and embeddings are a deterministic
bag-of-words hash. It exists only so the guardrails around the model (schema validation, retries, fallback, citation
and point checks, building isolation) can be tested without a running Ollama. Nothing here is used outside tests."""
from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Callable

import httpx

DIM = 1024
PRIMARY, FALLBACK, EMBED = "qwen3.5:27b", "qwen3.5:9b", "bge-m3"


def vector(text: str) -> list[float]:
    v = [0.0] * DIM
    for w in re.findall(r"[a-z0-9]+", text.lower()):
        v[int(hashlib.sha256(w.encode()).hexdigest(), 16) % DIM] += 1.0
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def schema_title(body: dict) -> str:
    """Name of the response model the request asks for (the JSON schema title, e.g. FindingsResponse)."""
    return str((body.get("format") or {}).get("title") or "")


class FakeOllama:
    def __init__(self, models: tuple[str, ...] = (PRIMARY, FALLBACK, EMBED)):
        self.models = list(models)
        self.replies: list[str] = []
        self.chat_fn: Callable[[dict], str | dict] | None = None
        self.fail_chat: set[str] = set()      # models whose /api/chat answers 404
        self.calls: list[dict] = []
        self.embed_calls = 0
        self.down = False

    def reply(self, *items: str | dict) -> None:
        self.replies += [x if isinstance(x, str) else json.dumps(x) for x in items]

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("connection refused (test double)", request=request)
        path = request.url.path
        if path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": m, "size": 1, "details": {"family": "test-double"}}
                                                        for m in self.models]})
        body = json.loads(request.content or b"{}")
        if path == "/api/chat":
            self.calls.append(body)
            if body.get("model") not in self.models or body.get("model") in self.fail_chat:
                return httpx.Response(404, json={"error": "model not found (test double)"})
            if self.chat_fn is not None:
                out = self.chat_fn(body)
                content = out if isinstance(out, str) else json.dumps(out)
            else:
                content = self.replies.pop(0) if self.replies else "{}"
            return httpx.Response(200, json={"model": body["model"], "message": {"role": "assistant", "content": content},
                                             "prompt_eval_count": 100, "eval_count": 20})
        if path == "/api/embed":
            if body.get("model") not in self.models:
                return httpx.Response(404, json={"error": "model not found (test double)"})
            self.embed_calls += 1
            return httpx.Response(200, json={"embeddings": [vector(t) for t in body.get("input") or []]})
        return httpx.Response(404, json={"error": "unknown path"})
