"""Reject cross-site state-changing requests (CSRF) and unexpected Host headers.

Browsers send Origin on cross-site POSTs. Same-origin app traffic and non-browser clients
(API key / curl) often omit Origin — those are allowed. When Origin is present it must match
CORS_ORIGINS or the request's own Host (same-origin).
"""
from __future__ import annotations

from urllib.parse import urlparse

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

from .config import get_settings
from .errors import envelope

SAFE = frozenset({"GET", "HEAD", "OPTIONS"})


def _origin_ok(origin: str, host: str, allowed: list[str]) -> bool:
    if origin in allowed:
        return True
    try:
        o = urlparse(origin)
    except Exception:  # noqa: BLE001
        return False
    if o.scheme not in ("http", "https") or not o.netloc:
        return False
    # same-origin: Origin host matches the Host the browser is talking to
    if host and o.netloc.lower() == host.lower():
        return True
    # allow http://localhost:N / http://127.0.0.1:N when Host is the other loopback name
    loop = {"localhost", "127.0.0.1", "[::1]"}
    ohost = (o.hostname or "").lower()
    hhost = (host.split(":")[0] if host else "").lower().strip("[]")
    if ohost in loop and hhost in loop:
        return True
    return False


class OriginCheckMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if request.method in SAFE or not request.url.path.startswith("/api/"):
            return await call_next(request)
        origin = (request.headers.get("origin") or "").strip()
        if not origin:
            return await call_next(request)
        s = get_settings()
        host = (request.headers.get("host") or "").strip()
        if _origin_ok(origin, host, s.cors_list):
            return await call_next(request)
        return envelope(403, "forbidden_origin",
                        "This request's Origin is not allowed. Use the Building Value Discovery UI or an allowed client.")
