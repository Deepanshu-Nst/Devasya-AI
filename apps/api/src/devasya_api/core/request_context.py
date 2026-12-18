"""Per-request context carried in a contextvar (readable from logging and error handlers)."""

from __future__ import annotations

from contextvars import ContextVar, Token

_request_id: ContextVar[str | None] = ContextVar("request_id", default=None)


def get_request_id() -> str | None:
    """Return the current request id, or ``None`` outside a request."""
    return _request_id.get()


def set_request_id(value: str) -> Token[str | None]:
    """Bind a request id; keep the token to restore with :func:`reset_request_id`."""
    return _request_id.set(value)


def reset_request_id(token: Token[str | None]) -> None:
    """Restore the previous request id."""
    _request_id.reset(token)
