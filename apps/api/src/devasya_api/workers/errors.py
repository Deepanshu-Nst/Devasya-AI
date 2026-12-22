"""Sanitised error text for ``outbox_events.last_error``.

Stored errors contain the exception class and a short message only. Payload values never
appear, URL credentials are masked, and the result is capped at 1000 characters (the
database constraint).
"""

from __future__ import annotations

import re

from pydantic import ValidationError

MAX_ERROR_LENGTH = 1000
_MAX_MESSAGE_LENGTH = 300
_URL_CREDENTIALS = re.compile(r"(?P<scheme>[a-zA-Z][a-zA-Z0-9+.-]*://)[^/\s@]*@")
_UNSAFE = re.compile(r"[^A-Za-z0-9 _.,:;()\[\]/=<>'\"-]")


class PermanentEventError(Exception):
    """The event can never succeed (unknown type, invalid payload). Dead-letter at once."""


def _clean(text: str) -> str:
    text = _URL_CREDENTIALS.sub(r"\g<scheme>***@", text)
    text = _UNSAFE.sub(" ", text)
    return " ".join(text.split())[:_MAX_MESSAGE_LENGTH]


def describe_validation_error(exc: ValidationError) -> str:
    """Field names and error types only. Pydantic's own message echoes input values."""
    parts = []
    for err in exc.errors(include_input=False, include_url=False, include_context=False):
        loc = ".".join(_clean(str(p))[:40] for p in err["loc"]) or "<root>"
        parts.append(f"{loc}({err['type']})")
    return "; ".join(parts[:10])


def sanitize_error(exc: BaseException) -> str:
    """Return ``ClassName: short message`` without payload values."""
    if isinstance(exc, ValidationError):
        message = describe_validation_error(exc)
    elif isinstance(exc, PermanentEventError):
        message = _clean(str(exc))
    else:
        message = _clean(str(exc))
    text = f"{type(exc).__name__}: {message}" if message else type(exc).__name__
    return text[:MAX_ERROR_LENGTH]
