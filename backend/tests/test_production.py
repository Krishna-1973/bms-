"""Production configuration: secrets and CORS checks, the demonstration-data switch, PDF rendering (when a PDF engine
is installed) and the docker compose definition."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.core.config import Settings, get_settings

API = "/api/v1"
ROOT = Path(__file__).resolve().parents[2]


def test_s3_needs_keys_from_environment():
    with pytest.raises(ValueError, match="S3_ACCESS_KEY"):
        Settings(storage_backend="s3", s3_access_key=None, s3_secret_key=None)
    assert Settings(storage_backend="s3", s3_access_key="k", s3_secret_key="s").storage_backend == "s3"


def test_production_rejects_wildcard_cors():
    with pytest.raises(ValueError, match="CORS_ORIGINS"):
        Settings(app_env="production", cors_origins="*")
    assert Settings(app_env="production", cors_origins="https://bvd.example.com").cors_list == ["https://bvd.example.com"]


def test_demo_switch(client, monkeypatch):
    assert client.get(f"{API}/reference").json()["demo_enabled"] is True
    monkeypatch.setattr(get_settings(), "enable_demo", False)
    assert client.get(f"{API}/reference").json()["demo_enabled"] is False
    r = client.post(f"{API}/demo")
    assert r.status_code == 403 and r.json()["error"]["code"] == "forbidden"


def test_frontend_has_no_secrets_or_hardcoded_api_host():
    fe = ROOT / "frontend"
    secret = re.compile(r"(secret|password|passwd|access_?key|api_?key|token)\w*['\"]?\s*[:=]\s*['\"`]", re.I)
    for f in [fe / "app" / "index.html", *sorted((fe / "app").glob("*.js"))]:
        text = f.read_text(encoding="utf-8")
        assert not secret.search(text), f"{f.name}: {secret.search(text).group(0)!r}"
        for host in ("localhost:8000", "127.0.0.1:8000"):
            assert host not in text, f"{f.name} hardcodes {host}"


@pytest.mark.pdf
def test_pdf_report_renders(client, pdf_engine):
    b = client.post(f"{API}/demo").json()
    r = client.post(f"{API}/buildings/{b['id']}/reports/executive", json={"framework": "airah", "formats": ["pdf"]})
    assert r.status_code == 201, r.text
    rep = r.json()
    assert rep["pdf_available"] and not rep["pdf_error"]
    assert rep["pdf_engine"] == pdf_engine and rep["page_count"] >= 1
    pdf = client.get(f"{API}/reports/{rep['id']}/download", params={"format": "pdf"})
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF") and pdf.headers["content-type"] == "application/pdf"
    client.delete(f"{API}/buildings/{b['id']}")


def test_pdf_unavailable_is_reported_not_fatal(client):
    from app.reports import render
    assert render.pdf_engine() is None  # PDF_ENGINE=off in the test settings
    b = client.post(f"{API}/demo").json()
    rep = client.post(f"{API}/buildings/{b['id']}/reports/detailed-gap-analysis",
                      json={"framework": "airah", "formats": ["html", "pdf"]}).json()
    assert rep["status"] == "ready" and rep["html_available"] and not rep["pdf_available"] and rep["pdf_error"]
    r = client.get(f"{API}/reports/{rep['id']}/download", params={"format": "pdf"})
    assert r.status_code in (404, 409)
    client.delete(f"{API}/buildings/{b['id']}")


def test_compose_services_have_healthchecks():
    yaml = pytest.importorskip("yaml")
    spec = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    svc = spec["services"]
    assert {"frontend", "backend", "db", "redis", "worker", "minio", "minio-init"} <= set(svc)
    one_shot = {name for name, s in svc.items() if s.get("restart") == "no"}
    assert one_shot == {"minio-init", "ollama-pull"}
    for name, s in svc.items():
        if name not in one_shot:
            assert "healthcheck" in s and s.get("restart") == "unless-stopped", name
    assert svc["backend"]["depends_on"]["db"]["condition"] == "service_healthy"
    assert svc["backend"]["depends_on"]["minio-init"]["condition"] == "service_completed_successfully"
    assert svc["worker"]["depends_on"]["backend"]["condition"] == "service_healthy"
    assert {"pgdata", "redisdata", "miniodata"} <= set(spec["volumes"])
    env = svc["backend"]["environment"]
    assert env["CELERY_EAGER"] == "false" and env["STORAGE_BACKEND"] == "s3" and env["RUN_MIGRATIONS"] == "1"
    assert svc["worker"]["environment"]["RUN_MIGRATIONS"] == "0"


def test_compose_ai_and_vector_setup():
    yaml = pytest.importorskip("yaml")
    spec = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    svc = spec["services"]
    assert svc["db"]["image"].startswith("pgvector/pgvector:pg16")
    for name in ("backend", "worker"):
        env = svc[name]["environment"]
        assert env["OLLAMA_BASE_URL"] == "${OLLAMA_BASE_URL:-http://host.docker.internal:11434}"
        assert env["OLLAMA_MODEL"] == "${OLLAMA_MODEL:-qwen3.5:27b}" and "bge-m3" in env["OLLAMA_EMBEDDING_MODEL"]
        assert "host.docker.internal:host-gateway" in svc[name]["extra_hosts"]
    for name in ("ollama", "ollama-pull"):
        assert svc[name]["profiles"] == ["ollama"]
    assert "ports" not in svc["ollama"]  # reachable only on the compose network
    assert "ollamadata" in spec["volumes"]
    dockerfile = (ROOT / "backend" / "Dockerfile").read_text(encoding="utf-8")
    assert "tesseract-ocr" in dockerfile and "tesseract-ocr-eng" in dockerfile
