from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .api.v1 import api_router
from .core import errors
from .core.auth import ApiKeyMiddleware
from .core.config import get_settings
from .core.database import session_factory
from .core.logging import RequestContextMiddleware, configure_logging
from .core.origin import OriginCheckMiddleware
from .services import catalogue_service

log = logging.getLogger("bvd")


def check_catalogue() -> None:
    """The seeded methodology catalogue must be the one this code reads; otherwise reports would cite stale data."""
    with session_factory()() as db:
        if catalogue_service.is_seeded(db):
            return
        # LF-normalised catalogue hash or a fresh DB: seed the current JSON files rather than aborting startup.
        if catalogue_service.seed_catalogues(db):
            db.commit()
            log.info("catalogue seeded", extra={"catalogue": catalogue_service.catalogue_version()[:12]})
            return
        raise RuntimeError(f"Methodology catalogue {catalogue_service.catalogue_version()[:12]} is not in the database. "
                           "Run `alembic upgrade head`.")


def probe_ai() -> None:
    """Report which local models are usable. Never blocks startup: without Ollama the deterministic platform still runs."""
    from .ai import registry
    from .processors import ocr
    st = registry.status(refresh=True)
    log.info("ai", extra={"enabled": st.enabled, "reachable": st.reachable, "chat_model": st.chat_model,
                          "embedding": st.embedding_model if st.embedding_available else None, "reason": st.reason,
                          "ocr": ocr.available()})


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    check_catalogue()
    log.info("startup", extra={"catalogue": catalogue_service.catalogue_version()[:12]})
    if get_settings().celery_eager and get_settings().app_env != "test":
        # in-process queues do not survive a restart: finish or close what the last run left "running"
        # (not under tests: the test database holds rows left mid-way on purpose, and requeued work would outlive them)
        try:
            from .services.recovery import recover
            with session_factory()() as db:
                recover(db)
        except Exception:  # noqa: BLE001 - recovery must never stop the app from starting
            log.exception("startup recovery failed")
    import asyncio
    await asyncio.get_running_loop().run_in_executor(None, probe_ai)
    yield


def create_app() -> FastAPI:
    s = get_settings()
    configure_logging(s.log_level, s.log_json)
    app = FastAPI(title="Building Value Discovery API", version="2.0.0", lifespan=lifespan,
                  description="HVAC & BMS value discovery: NSW OEH 20 strategies, AIRAH DA28 and ASHRAE G36-2021. "
                              "AIRAH and ASHRAE G36 are analysed and reported separately.")
    # innermost first: 401/403 still get CORS headers and the request id
    app.add_middleware(ApiKeyMiddleware)
    app.add_middleware(OriginCheckMiddleware)
    app.add_middleware(CORSMiddleware, allow_origins=s.cors_list, allow_methods=["GET", "POST", "PUT", "DELETE"],
                       allow_headers=["Content-Type", "X-Request-ID", "X-API-Key", "Authorization"],
                       expose_headers=["X-Request-ID", "Content-Disposition"])
    # allow testclient / health probes that send host=testserver; production installs set TRUSTED_HOSTS
    hosts = [*s.trusted_host_list, "testserver"]
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts)
    app.add_middleware(RequestContextMiddleware)
    errors.install(app)
    app.include_router(api_router)
    if s.frontend_dir:
        from fastapi.staticfiles import StaticFiles
        fe = Path(s.frontend_dir)
        front = fe / "app"  # the report screen is the only UI
        if not (front / "index.html").is_file():
            raise RuntimeError(f"FRONTEND_DIR {s.frontend_dir} has no app/index.html")
        if (fe / "assets").is_dir():
            # report previews reference /assets (logo, fonts)
            app.mount("/assets", StaticFiles(directory=fe / "assets"), name="assets")

        class NoCacheStaticFiles(StaticFiles):
            async def get_response(self, path: str, scope):  # type: ignore[override]
                resp = await super().get_response(path, scope)
                resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
                return resp

        app.mount("/", NoCacheStaticFiles(directory=front, html=True), name="frontend")
    return app


app = create_app()
