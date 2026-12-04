"""Application errors and the JSON error envelope every endpoint returns:

    {"error": {"code": "not_found", "message": "Building not found", "details": null, "request_id": "..."}}
"""
from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from .logging import request_id_var


class AppError(Exception):
    status = 400
    code = "bad_request"

    def __init__(self, message: str, details: Any = None, code: str | None = None):
        super().__init__(message)
        self.message = message
        self.details = details
        if code:
            self.code = code


class NotFound(AppError):
    status, code = 404, "not_found"


class Conflict(AppError):
    status, code = 409, "conflict"


class ValidationFailed(AppError):
    status, code = 422, "validation_failed"


class PayloadTooLarge(AppError):
    status, code = 413, "payload_too_large"


class UnsupportedMedia(AppError):
    status, code = 415, "unsupported_media_type"


class Forbidden(AppError):
    status, code = 403, "forbidden"


class Unavailable(AppError):
    status, code = 503, "unavailable"


_CODES = {400: "bad_request", 401: "unauthorized", 403: "forbidden", 404: "not_found", 405: "method_not_allowed",
          409: "conflict", 413: "payload_too_large", 415: "unsupported_media_type", 422: "validation_failed",
          500: "internal_error", 503: "unavailable"}


def envelope(status: int, code: str, message: str, details: Any = None) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message, "details": details,
                                                               "request_id": request_id_var.get()}})


def install(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_: Request, e: AppError) -> JSONResponse:
        return envelope(e.status, e.code, e.message, e.details)

    from ..document_processing.pdf_text import DocumentError

    @app.exception_handler(DocumentError)
    async def _document(_: Request, e: DocumentError) -> JSONResponse:
        return envelope(422, "document_unreadable", str(e))

    @app.exception_handler(HTTPException)
    async def _http(_: Request, e: HTTPException) -> JSONResponse:
        msg = e.detail if isinstance(e.detail, str) else "Request failed"
        details = None if isinstance(e.detail, str) else e.detail
        return envelope(e.status_code, _CODES.get(e.status_code, "error"), msg, details)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, e: RequestValidationError) -> JSONResponse:
        details = [{"loc": list(err.get("loc", ())), "msg": err.get("msg"), "type": err.get("type")} for err in e.errors()]
        first = details[0] if details else {}
        where = ".".join(str(p) for p in first.get("loc", [])[1:]) or "request"
        return envelope(422, "validation_failed", f"{where}: {first.get('msg', 'invalid')}", details)

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, e: Exception) -> JSONResponse:
        import logging
        logging.getLogger("bvd").exception("Unhandled error")
        return envelope(500, "internal_error", "Internal server error")
