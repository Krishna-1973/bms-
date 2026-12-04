"""The Executive Report is approved and frozen: its HTML and its PDF text must not change when the Detailed Gap Analysis
is reworked. IDs, fingerprints and dates are normalised; everything else is compared with tests/fixtures/exec_golden.json.
Set EXEC_GOLDEN_UPDATE=1 to rewrite the fixture after an intended change to the executive report."""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
from pathlib import Path

import pdfplumber
import pytest

from app.reports import render

API = "/api/v1"
GOLDEN = Path(__file__).parent / "fixtures" / "exec_golden.json"
UPDATE = os.environ.get("EXEC_GOLDEN_UPDATE") == "1"
MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"
_SUBS = [
    (re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I), "<uuid>"),
    (re.compile(r"\b[0-9a-f]{32}\b"), "<hex>"),
    (re.compile(r"\b[0-9a-f]{64}\b"), "<hex>"),
    (re.compile(r"\b\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(\+00:00|Z)?( UTC)?"), "<ts>"),
    (re.compile(r"\b\d{4}-\d{2}-\d{2}\b"), "<date>"),
    (re.compile(r"\b\d{1,2}/\d{1,2}/\d{4}, \d{1,2}:\d{2}:\d{2}"), "<ts>"),
    # the PDF footer's date and clock time, which the watermark letters interleave differently from run to run
    (re.compile(r"generated .{0,40}?UTC"), "generated <ts> UTC"),
    (re.compile(rf"\b\d{{1,2}} ({MONTHS}|[A-Z][a-z]{{2}}) \d{{4}}\b"), "<date>"),
    (re.compile(r"\b(fingerprint|data version) [0-9a-f]{6,64}"), r"\1 <hex>"),
    (re.compile(r'"(fingerprint|data_version|generated_at|created_at|ts)": ?"[^"]*"'), r'"\1": "<v>"'),
]


def _normal(s: str) -> str:
    for rx, rep in _SUBS:
        s = rx.sub(rep, s)
    return re.sub(r"[ \t]+", " ", s)


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def _exec_report(client, bid: str, pdf: bool) -> dict:
    assert client.post(f"{API}/buildings/{bid}/analysis/airah", json={}).json()["status"] == "succeeded"
    r = client.post(f"{API}/buildings/{bid}/reports/pair",
                    json={"framework": "airah", "formats": ["html", "pdf"] if pdf else ["html"], "ai_summary": False})
    assert r.status_code == 201, r.text
    rep = r.json()["executive"]
    out = {"html": client.get(f"{API}/reports/{rep['id']}/download", params={"format": "html"}).text}
    if pdf:
        assert rep["pdf_available"], rep
        data = client.get(f"{API}/reports/{rep['id']}/download", params={"format": "pdf"}).content
        with pdfplumber.open(io.BytesIO(data)) as doc:
            out["pages"] = [_normal(re.sub(r"\s*\n\s*", " ", (p.extract_text() or "").replace("-\n", "-")))
                            for p in doc.pages]
    return out


@pytest.fixture(scope="module")
def exec_reports(client):
    from app.ai import registry
    from app.ai.registry import AiStatus
    from app.core.config import get_settings
    s = get_settings()
    before = s.pdf_engine
    s.pdf_engine = "auto"
    orig_status = registry.status
    registry.status = lambda refresh=False: AiStatus(  # type: ignore[assignment]
        enabled=False, reachable=False, base_url=s.ollama_base_url,
        primary_model=s.ollama_model, fallback_model=s.ollama_fallback_model,
        embedding_model=s.ollama_embedding_model, reason="mocked in golden test",
    )
    from unittest.mock import patch
    calls: list[str] = []
    def _track(*a, **k):
        calls.append("ollama")
        raise RuntimeError("Ollama must not be called from golden tests")
    try:
        with patch("app.ai.client.httpx.Client", side_effect=_track), \
             patch("app.ai.client.httpx.AsyncClient", side_effect=_track):
            pdf = render.pdf_engine() is not None
            demo = client.post(f"{API}/demo").json()["id"]
            partial = client.post(f"{API}/buildings", json={"name": "Partial Data House"}).json()["id"]
            yield {"pdf": pdf, "demo": _exec_report(client, demo, pdf),
                   "partial": _exec_report(client, partial, pdf), "ollama_calls": calls}
    finally:
        registry.status = orig_status
        s.pdf_engine = before


def _golden(reports: dict) -> dict:
    cur = {k: {"html": _sha(_normal(reports[k]["html"])), "pages": reports[k].get("pages")} for k in ("demo", "partial")}
    if UPDATE:
        if not reports["pdf"] and GOLDEN.exists():
            old = json.loads(GOLDEN.read_text(encoding="utf-8"))
            for k in cur:
                cur[k]["pages"] = old[k]["pages"]
        GOLDEN.write_text(json.dumps(cur, indent=1, ensure_ascii=False), encoding="utf-8")
    return json.loads(GOLDEN.read_text(encoding="utf-8"))


def test_executive_html_is_unchanged(exec_reports):
    g = _golden(exec_reports)
    for k in ("demo", "partial"):
        assert _sha(_normal(exec_reports[k]["html"])) == g[k]["html"], f"executive HTML changed ({k})"


def test_executive_pdf_text_is_unchanged(exec_reports):
    if not exec_reports["pdf"]:
        pytest.skip("No PDF engine")
    g = _golden(exec_reports)
    for k in ("demo", "partial"):
        assert len(exec_reports[k]["pages"]) == len(g[k]["pages"]), k
        for i, (a, b) in enumerate(zip(exec_reports[k]["pages"], g[k]["pages"], strict=True), 1):
            assert a == b, f"executive PDF page {i} changed ({k})"


def test_exec_golden_does_not_call_ollama(exec_reports):
    """Fix 9: golden path must not invoke the live Ollama client."""
    assert exec_reports.get("ollama_calls", []) == []

