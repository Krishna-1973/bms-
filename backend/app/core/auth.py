"""Optional shared API key for /api/ (API_KEY), for other applications that connect over the network.

Without API_KEY every request passes, as before. With it, a request needs the key in X-API-Key or
`Authorization: Bearer <key>`, except: the person at this machine (loopback) when API_KEY_LOCAL_EXEMPT is on, CORS
preflights, and the health checks and /auth/me, which tell a caller whether a key is needed. Behind a reverse proxy on
the same machine every request arrives from loopback unless the proxy forwards X-Forwarded-For, so set
API_KEY_LOCAL_EXEMPT=false there.
"""
from __future__ import annotations

import hmac

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

from .config import get_settings
from .errors import envelope

OPEN_PATHS = frozenset({"/api/v1/health", "/api/v1/health/ready", "/api/v1/auth/me"})
LOOPBACK = frozenset({"127.0.0.1", "::1"})


def presented_key(request: Request) -> str | None:
    key = request.headers.get("x-api-key", "").strip()
    if key:
        return key
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() == "bearer" and token.strip():
        return token.strip()
    # EventSource in browsers cannot send custom headers; allow ?api_key= only on the SSE stream
    if request.url.path == "/api/v1/events/stream":
        qkey = request.query_params.get("api_key", "").strip()
        if qkey:
            return qkey
    return None


def is_loopback(request: Request) -> bool:
    if request.client is None or request.client.host not in LOOPBACK:
        return False
    xff = request.headers.get("x-forwarded-for", "").strip()
    if xff:
        first_ip = xff.split(",")[0].strip()
        if first_ip not in LOOPBACK:
            return False
    xri = request.headers.get("x-real-ip", "").strip()
    if xri and xri not in LOOPBACK:
        return False
    return True


def key_valid(request: Request) -> bool:
    expected, got = get_settings().api_key, presented_key(request)
    if not expected or not got:
        return False
    return hmac.compare_digest(got.encode(), expected.encode())


def is_authorized(request: Request) -> bool:
    s = get_settings()
    if not s.api_key:
        return True
    if s.api_key_local_exempt and is_loopback(request):
        return True
    return key_valid(request)


class ApiKeyMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        path = request.url.path
        if request.method == "OPTIONS" or not path.startswith("/api/") or path in OPEN_PATHS or is_authorized(request):
            return await call_next(request)
        message = ("The API key is missing or wrong. Send it in the X-API-Key header."
                   if presented_key(request) is None else "The API key is wrong.")
        return envelope(401, "unauthorized", message)
