"""Consistent error envelope and exception handlers.

Envelope: ``{"error": {"code", "message", "request_id", "details"}}``.

Unhandled exceptions are caught in ``RequestIdMiddleware`` (Starlette's own 500 handler sits
outside user middleware and would lose the request id header). That path logs the stack trace
and returns a generic message, never the exception text.
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

from devasya_api.core.request_context import get_request_id


class ErrorBody(BaseModel):
    """Inner error object."""

    code: str
    message: str
    request_id: str
    details: list[Any] | None = None


class ErrorEnvelope(BaseModel):
    """Response model for every error."""

    error: ErrorBody


class AppError(Exception):
    """Base class for expected, client-visible errors."""

    code: str = "app_error"
    status_code: int = 400

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        status_code: int | None = None,
        details: list[Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.headers = headers
        self.message = message
        if code is not None:
            self.code = code
        if status_code is not None:
            self.status_code = status_code
        self.details = details


def error_response(
    status_code: int,
    code: str,
    message: str,
    *,
    request_id: str | None = None,
    details: list[Any] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    """Build an envelope response."""
    body = ErrorEnvelope(
        error=ErrorBody(
            code=code,
            message=message,
            request_id=request_id or get_request_id() or "unknown",
            details=details,
        )
    )
    return JSONResponse(status_code=status_code, content=body.model_dump(), headers=headers)


def internal_error_response(request_id: str) -> JSONResponse:
    """Generic 500 response. Never includes exception text."""
    return error_response(
        500, "internal_error", "An internal error occurred.", request_id=request_id
    )


_STATUS_CODES = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    422: "validation_error",
    429: "rate_limited",
}


async def _app_error_handler(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, AppError)  # noqa: S101 - narrowing for the type checker
    return error_response(
        exc.status_code, exc.code, exc.message, details=exc.details, headers=exc.headers
    )


async def _http_exception_handler(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)  # noqa: S101
    code = _STATUS_CODES.get(exc.status_code, "http_error")
    headers: dict[str, str] | None = None
    message = str(exc.detail)
    details: list[Any] | None = None
    if isinstance(exc, HTTPException):
        headers = dict(exc.headers) if exc.headers else None
        if isinstance(exc.detail, dict) and "code" in exc.detail:
            code = str(exc.detail["code"])
            message = str(exc.detail.get("message", message))
    return error_response(exc.status_code, code, message, details=details, headers=headers)


async def _validation_handler(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)  # noqa: S101
    details = [
        {"loc": list(err["loc"]), "msg": err["msg"], "type": err["type"]} for err in exc.errors()
    ]
    return error_response(422, "validation_error", "Request validation failed.", details=details)


def register_exception_handlers(app: FastAPI) -> None:
    """Install envelope handlers for AppError, HTTP errors and validation errors."""
    app.add_exception_handler(AppError, _app_error_handler)
    app.add_exception_handler(StarletteHTTPException, _http_exception_handler)
    app.add_exception_handler(RequestValidationError, _validation_handler)


class UnauthorizedError(AppError):
    """401. Always advertises the Bearer scheme."""

    code = "unauthorized"
    status_code = 401

    def __init__(
        self, message: str = "Authentication required.", *, code: str | None = None
    ) -> None:
        super().__init__(message, code=code, headers={"WWW-Authenticate": "Bearer"})


class ForbiddenError(AppError):
    code = "forbidden"
    status_code = 403

    def __init__(self, message: str = "You do not have permission to do this.") -> None:
        super().__init__(message)


class NotFoundError(AppError):
    code = "not_found"
    status_code = 404

    def __init__(self, message: str = "Resource not found.") -> None:
        super().__init__(message)


class ConflictError(AppError):
    code = "conflict"
    status_code = 409

    def __init__(
        self, message: str = "The request conflicts with current state.", *, code: str | None = None
    ) -> None:
        super().__init__(message, code=code)


class InvalidPageFilterError(AppError):
    """422. ``page_ids`` contains ids that are not live pages of the workspace.

    Foreign, unknown and archived ids are indistinguishable (no cross-tenant probing).
    """

    code = "invalid_page_ids"
    status_code = 422

    def __init__(self) -> None:
        super().__init__("page_ids must be pages of this workspace.")


class RetrievalTimeoutError(AppError):
    code = "retrieval_timeout"
    status_code = 504

    def __init__(self) -> None:
        super().__init__("Search timed out.")


class SemanticSearchUnavailableError(AppError):
    code = "semantic_search_unavailable"
    status_code = 503

    def __init__(self) -> None:
        super().__init__("Semantic search is not available.")
