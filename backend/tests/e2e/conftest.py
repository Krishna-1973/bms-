"""Runs the real app (uvicorn serving the API and ../frontend) on a free port with a throwaway SQLite database and
storage folder, for the Playwright tests. Skipped when Playwright or its Chromium build is not installed."""
from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[2]
FRONTEND = BACKEND.parent / "frontend"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _chromium_available() -> bool:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return False
    try:
        with sync_playwright() as p:
            return Path(p.chromium.executable_path).exists()
    except Exception:  # noqa: BLE001 - any failure here means the browser cannot be used
        return False


def pytest_collection_modifyitems(config, items):
    e2e = [i for i in items if "e2e" in i.keywords]
    if e2e and not _chromium_available():
        skip = pytest.mark.skip(reason="Playwright Chromium not installed (python -m playwright install chromium)")
        for i in e2e:
            i.add_marker(skip)


@pytest.fixture(scope="session")
def live_server(tmp_path_factory):
    work = tmp_path_factory.mktemp("e2e")
    env = {
        **os.environ,
        "APP_ENV": "test",
        "DATABASE_URL": "sqlite:///" + str(work / "e2e.db").replace("\\", "/"),
        "STORAGE_BACKEND": "local",
        "STORAGE_DIR": str(work / "storage"),
        "CELERY_EAGER": "true",
        "ENABLE_DEMO": "true",
        "FRONTEND_DIR": str(FRONTEND),
        "LOG_JSON": "false",
        "LOG_LEVEL": "WARNING",
        "PDF_ENGINE": "auto",  # the unit-test settings switch PDFs off; Chromium is installed whenever these tests run
    }
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, env=env, check=True,
                   capture_output=True)
    port = _free_port()
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
                            cwd=BACKEND, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + 60
        while True:
            try:
                with urllib.request.urlopen(f"{base}/api/v1/health/ready", timeout=2) as r:
                    if r.status == 200:
                        break
            except OSError:
                pass
            if proc.poll() is not None or time.monotonic() > deadline:
                raise RuntimeError("the app did not start")
            time.sleep(0.3)
        yield base
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        shutil.rmtree(work, ignore_errors=True)


@pytest.fixture(scope="session")
def browser_context_args(browser_context_args):
    return {**browser_context_args, "accept_downloads": True, "viewport": {"width": 1400, "height": 1000}}
