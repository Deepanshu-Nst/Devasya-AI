"""Pure ASGI middleware: request id propagation and access logging."""

from __future__ import annotations

import logging
import re
import time
import uuid

import sentry_sdk
from opentelemetry import trace
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from devasya_api.core.errors import internal_error_response
from devasya_api.core.request_context import reset_request_id, set_request_id

REQUEST_ID_HEADER = "X-Request-ID"
_SAFE_ID = re.compile(r"[A-Za-z0-9._-]{1,128}")

access_logger = logging.getLogger("devasya_api.access")


def resolve_request_id(raw: str | None) -> str:
    """Accept a client id only if it is short and uses safe characters."""
    if raw is not None and _SAFE_ID.fullmatch(raw):
        return raw
    return str(uuid.uuid4())


class RequestIdMiddleware:
    """Sets the request id contextvar, echoes it, and logs one access line per request."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        raw: str | None = None
        for key, value in scope["headers"]:
            if key == b"x-request-id":
                raw = value.decode("latin-1")
                break
        request_id = resolve_request_id(raw)
        token = set_request_id(request_id)
        # Correlation: tag the active trace span and the Sentry scope (both no-ops when off).
        span = trace.get_current_span()
        if span.is_recording():
            span.set_attribute("devasya.request_id", request_id)
        sentry_sdk.get_isolation_scope().set_tag("request_id", request_id)
        started = time.perf_counter()
        status_code = 500

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = request_id
            await send(message)

        try:
            try:
                await self.app(scope, receive, send_wrapper)
            except Exception:
                # Last line of defence: log the stack trace, return a generic envelope.
                access_logger.exception("unhandled exception")
                response = internal_error_response(request_id)
                await response(scope, receive, send_wrapper)
        finally:
            access_logger.info(
                "request completed",
                extra={
                    "method": scope["method"],
                    "path": scope["path"],
                    "status": status_code,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                },
            )
            reset_request_id(token)
