import os
import shutil
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND / "tests"))

TMP = BACKEND / "tests" / "_tmp"
os.environ.update({
    "APP_ENV": "test",
    # TEST_DATABASE_URL runs the suite against another database, e.g. a scratch Postgres
    "DATABASE_URL": os.environ.get("TEST_DATABASE_URL") or "sqlite:///" + str(TMP / "test.db").replace("\\", "/"),
    "STORAGE_BACKEND": "local",
    "STORAGE_DIR": str(TMP / "storage"),
    "CELERY_EAGER": "true",
    "ENABLE_DEMO": "true",
    "LOG_JSON": "false",
    "LOG_LEVEL": "WARNING",
    # AI is off by default so no background threads or network calls; AI tests install an httpx MockTransport
    "AI_ENABLED": "false",
    "OCR_ENABLED": "false",
    # HTML only, so report tests do not start a browser; the pdf-marked tests switch it on (pdf_engine fixture)
    "PDF_ENGINE": "off",
})


def _migrate() -> None:
    from alembic.config import Config

    from alembic import command
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.attributes["configure_logger"] = False
    command.upgrade(cfg, "head")


@pytest.fixture(scope="session")
def migrated_db():
    shutil.rmtree(TMP, ignore_errors=True)
    TMP.mkdir(parents=True, exist_ok=True)
    _migrate()
    yield
    from app.core.database import get_engine
    get_engine().dispose()


@pytest.fixture(scope="session")
def client(migrated_db):
    from fastapi.testclient import TestClient

    from app.main import app
    with TestClient(app) as c:
        yield c


@pytest.fixture
def db(migrated_db):
    from app.core.database import session_factory
    s = session_factory()()
    try:
        yield s
        s.commit()
    finally:
        s.close()


@pytest.fixture
def pdf_engine(monkeypatch):
    """PDF rendering on for one test (Chromium, else WeasyPrint); skipped when neither engine runs here."""
    from app.core.config import get_settings
    from app.reports import render
    monkeypatch.setattr(get_settings(), "pdf_engine", "auto")
    engine = render.pdf_engine()
    if engine is None:
        pytest.skip("No PDF engine: install Chromium (python -m playwright install chromium) or WeasyPrint's libraries")
    return engine


@pytest.fixture
def fake_ollama(monkeypatch, migrated_db):
    """AI switched on for one test, with every Ollama call answered by the test double in tests/ollama_double.py."""
    import httpx
    from ollama_double import EMBED, FALLBACK, PRIMARY, FakeOllama

    from app.ai import client as ai_client
    from app.core.config import get_settings
    s = get_settings()
    for k, v in {"ai_enabled": True, "ollama_model": PRIMARY, "ollama_fallback_model": FALLBACK,
                 "ollama_embedding_model": EMBED, "ai_max_retries": 2}.items():
        monkeypatch.setattr(s, k, v)
    fake = FakeOllama()
    ai_client.set_transport(httpx.MockTransport(fake.handler))
    yield fake
    import threading
    for t in threading.enumerate():
        if t.name.startswith("bvd-"):
            t.join(timeout=60)
    ai_client.set_transport(None)
