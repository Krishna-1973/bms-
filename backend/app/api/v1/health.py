from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from ...core.auth import is_authorized
from ...core.config import get_settings
from ...core.database import session_factory
from ...core.security import LOCAL_ACTOR
from ...services import catalogue_service
from ...services.storage import get_storage

router = APIRouter(tags=["health"])


@router.get("/health", summary="Liveness")
def health() -> dict:
    return {"status": "ok"}


def _check_db() -> dict:
    with session_factory()() as db:
        db.execute(text("SELECT 1"))
        if not catalogue_service.is_seeded(db):
            return {"ok": False, "detail": "catalogue not seeded for this code version (run alembic upgrade head)"}
    return {"ok": True}


def _check_storage() -> dict:
    get_storage().check()
    return {"ok": True, "backend": get_settings().storage_backend}


def _check_broker() -> dict:
    s = get_settings()
    if s.celery_eager:
        return {"ok": True, "mode": "eager (tasks run in the API process)"}
    from kombu import Connection
    with Connection(s.celery_broker_url, connect_timeout=3) as c:
        c.ensure_connection(max_retries=1)
    return {"ok": True, "mode": "broker"}


@router.get("/health/ready", summary="Readiness: database, storage and task broker")
def ready() -> JSONResponse:
    checks: dict[str, dict] = {}
    for name, fn in (("database", _check_db), ("storage", _check_storage), ("broker", _check_broker)):
        try:
            checks[name] = fn()
        except Exception as e:  # noqa: BLE001 - report any failure as not ready
            checks[name] = {"ok": False, "detail": type(e).__name__}
    ok = all(c["ok"] for c in checks.values())
    return JSONResponse(status_code=200 if ok else 503, content={"status": "ready" if ok else "not_ready", "checks": checks})


@router.get("/auth/me", tags=["auth"], summary="Current actor, and whether this caller needs or has the API key")
def me(request: Request) -> dict:
    return {"id": LOCAL_ACTOR.id, "name": LOCAL_ACTOR.name, "anonymous": LOCAL_ACTOR.anonymous,
            "mode": "single-tenant, no login (this release)",
            "auth_required": bool(get_settings().api_key), "authenticated": is_authorized(request)}
