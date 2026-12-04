"""The report screen (frontend/app) is the only UI, served at /. The shared /assets folder (logo, fonts) is served for
report previews. The old workspace is gone, so its paths are 404. Builds its own app with FRONTEND_DIR set."""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"


@pytest.fixture
def served(monkeypatch, migrated_db):
    from app.main import create_app
    monkeypatch.setattr(get_settings(), "frontend_dir", FRONTEND)
    return TestClient(create_app())


def test_report_screen_is_the_front_page(served):
    r = served.get("/")
    assert r.status_code == 200
    assert "Upload your documents" in r.text and 'id="go"' in r.text
    assert served.get("/app.js").status_code == 200
    assert served.get("/app.css").status_code == 200


def test_old_workspace_is_gone(served):
    assert served.get("/classic/").status_code == 404
    assert served.get("/js/api.js").status_code == 404
    assert served.get("/css/main.css").status_code == 404


def test_shared_assets_are_served_at_root(served):
    assert served.get("/assets/mark.png").status_code == 200


def test_api_is_not_shadowed_by_the_front_page(served):
    assert served.get("/api/v1/health").json() == {"status": "ok"}
    assert served.get("/api/v1/does-not-exist").status_code == 404
