"""The optional API key (core/auth.py): off by default; when set, /api/ needs it except the health checks, /auth/me and
callers on this machine (loopback) while API_KEY_LOCAL_EXEMPT is on. TestClient's client host is "testclient", so these
requests count as coming from another machine."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings

API = "/api/v1"
KEY = "test-key-0123456789abcdef"


@pytest.fixture
def keyed(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "api_key", KEY)
    return client


def test_no_key_configured_is_open(client):
    assert get_settings().api_key is None
    assert client.get(f"{API}/buildings").status_code == 200
    me = client.get(f"{API}/auth/me").json()
    assert me["auth_required"] is False and me["authenticated"] is True


def test_key_required_when_configured(keyed):
    r = keyed.get(f"{API}/buildings")
    assert r.status_code == 401
    body = r.json()["error"]
    assert body["code"] == "unauthorized" and "X-API-Key" in body["message"] and body["request_id"]


def test_wrong_key_rejected(keyed):
    r = keyed.get(f"{API}/buildings", headers={"X-API-Key": "not-the-key-at-all"})
    assert r.status_code == 401 and r.json()["error"]["message"] == "The API key is wrong."
    assert keyed.get(f"{API}/buildings", headers={"Authorization": "Bearer nope"}).status_code == 401


def test_header_and_bearer_accepted(keyed):
    assert keyed.get(f"{API}/buildings", headers={"X-API-Key": KEY}).status_code == 200
    assert keyed.get(f"{API}/buildings", headers={"Authorization": f"Bearer {KEY}"}).status_code == 200
    r = keyed.post(f"{API}/buildings", json={"name": "Key test"}, headers={"X-API-Key": KEY})
    assert r.status_code == 201
    assert keyed.delete(f"{API}/buildings/{r.json()['id']}", headers={"X-API-Key": KEY}).status_code == 204


def test_health_and_me_stay_open(keyed):
    assert keyed.get(f"{API}/health").status_code == 200
    assert keyed.get(f"{API}/health/ready").status_code == 200
    me = keyed.get(f"{API}/auth/me").json()
    assert me["auth_required"] is True and me["authenticated"] is False
    assert keyed.get(f"{API}/auth/me", headers={"X-API-Key": KEY}).json()["authenticated"] is True


def test_docs_and_openapi_stay_open(keyed):
    assert keyed.get("/openapi.json").status_code == 200


def test_cors_preflight_allows_key_header(keyed, monkeypatch):
    monkeypatch.setattr(get_settings(), "cors_origins", "http://localhost:8080")
    r = keyed.options(f"{API}/buildings", headers={"Origin": "http://localhost:8080", "Access-Control-Request-Method": "GET",
                                                    "Access-Control-Request-Headers": "x-api-key"})
    assert r.status_code == 200
    assert "x-api-key" in r.headers["access-control-allow-headers"].lower()


@pytest.mark.parametrize("exempt,status", [(True, 200), (False, 401)])
def test_loopback_exemption(migrated_db, monkeypatch, exempt, status):
    from app.main import app

    async def from_loopback(scope, receive, send):
        await app({**scope, "client": ("127.0.0.1", 50000)}, receive, send)

    monkeypatch.setattr(get_settings(), "api_key", KEY)
    monkeypatch.setattr(get_settings(), "api_key_local_exempt", exempt)
    assert TestClient(from_loopback).get(f"{API}/buildings").status_code == status


def test_loopback_with_forwarded_for_requires_key(migrated_db, monkeypatch):
    from app.main import app

    async def from_proxy(scope, receive, send):
        await app({**scope, "client": ("127.0.0.1", 50000)}, receive, send)

    monkeypatch.setattr(get_settings(), "api_key", KEY)
    monkeypatch.setattr(get_settings(), "api_key_local_exempt", True)
    c = TestClient(from_proxy)
    assert c.get(f"{API}/buildings", headers={"X-Forwarded-For": "203.0.113.5"}).status_code == 401
    assert c.get(f"{API}/buildings", headers={"X-Real-IP": "203.0.113.5"}).status_code == 401
    assert c.get(f"{API}/buildings", headers={"X-Forwarded-For": "203.0.113.5", "X-API-Key": KEY}).status_code == 200


def test_short_key_rejected_by_settings():
    with pytest.raises(ValueError):
        Settings(api_key="short")
