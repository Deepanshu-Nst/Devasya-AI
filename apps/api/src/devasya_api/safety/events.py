"""Security events: sanitized records of detections and denials (``security_events``).

``record_security_event`` inserts one row inside the caller's transaction. Two callers:

* the API (``devasya_app``): the session must be a tenant transaction with ``app.user_id``
  set (``set_request_context``); RLS accepts the row only when that user is a current member
  of the workspace and ``user_id`` is ``None`` or the same user;
* the workers (``devasya_worker``): may insert any row (insert-only, no read).

``details`` is reduced by :func:`sanitize_details` to counts, categories, flags, ids and
short identifiers. Free text, content and anything that looks like a secret is dropped, and
the result is bounded well below the 4 KB table constraint. The caller decides whether a
failure to record should fail its own work; :func:`record_security_event_quietly` runs the
insert in a savepoint and swallows errors so the caller's transaction survives.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Mapping
from typing import Any, Literal, get_args
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger("devasya_api.safety")

Category = Literal[
    "prompt_injection",
    "tool_denied",
    "ssrf_blocked",
    "approval_required",
    "unsupported_claim",
    "sensitive_data",
    "rate_limited",
]
Source = Literal["ask", "agent", "mcp_server", "mcp_client", "voice", "ingestion", "graph"]
Severity = Literal["low", "medium", "high"]

CATEGORIES: frozenset[str] = frozenset(get_args(Category))
SOURCES: frozenset[str] = frozenset(get_args(Source))
SEVERITIES: frozenset[str] = frozenset(get_args(Severity))

MAX_DETAILS_BYTES = 2048
MAX_KEYS = 24
MAX_LIST_ITEMS = 16
MAX_DEPTH = 2
_KEY = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
_DETECTOR = re.compile(r"^[a-z][a-z0-9_:.-]{0,63}$")
# Short identifier-like strings only: labels, codes, versions, tool names. No spaces, so no
# sentences of content can be stored.
_SAFE_STRING = re.compile(r"^[A-Za-z0-9_:.@/+#-]{1,64}$")
# Keys that could carry content or credentials are never stored, whatever their value.
_FORBIDDEN_KEY_PARTS = (
    "text",
    "content",
    "query",
    "question",
    "answer",
    "snippet",
    "excerpt",
    "body",
    "prompt",
    "message",
    "secret",
    "password",
    "token",
    "credential",
    "authorization",
    "cookie",
    "api_key",
    "apikey",
    "header",
    "email",
    "url",
)
# Strings that look like credentials even under an innocent key.
_SECRET_VALUE = re.compile(
    r"^(sk-|pk-|ghp_|gho_|xox[abp]-|eyJ|AKIA|Bearer|Basic|dvs_|-----BEGIN)|[A-Za-z0-9+/_-]{40,}",
)


_INSERT = text(
    "INSERT INTO security_events "
    "(workspace_id, user_id, run_id, category, source, severity, detector, details) "
    "VALUES (:workspace_id, :user_id, :run_id, :category, :source, :severity, :detector, "
    "CAST(:details AS jsonb))"
)


def _forbidden_key(key: str) -> bool:
    return any(part in key for part in _FORBIDDEN_KEY_PARTS)


def _clean_value(value: Any, depth: int) -> Any:
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int | float):
        return value if isinstance(value, int) or value == value else None  # drop NaN
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, str):
        if _SAFE_STRING.fullmatch(value) and not _SECRET_VALUE.search(value):
            return value
        return None
    if isinstance(value, list | tuple | set | frozenset):
        items = [_clean_value(v, depth + 1) for v in list(value)[:MAX_LIST_ITEMS]]
        cleaned = [v for v in items if v is not None and not isinstance(v, dict | list)]
        return cleaned
    if isinstance(value, Mapping) and depth < MAX_DEPTH:
        return _clean_mapping(value, depth + 1)
    return None


def _clean_mapping(details: Mapping[str, Any], depth: int) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in details.items():
        if len(out) >= MAX_KEYS:
            break
        if not isinstance(key, str) or not _KEY.fullmatch(key) or _forbidden_key(key):
            continue
        cleaned = _clean_value(value, depth)
        if cleaned is None and value is not None:
            continue
        out[key] = cleaned
    return out


def sanitize_details(details: Mapping[str, Any] | None) -> dict[str, Any]:
    """Counts, flags, ids and short identifiers only; bounded to ``MAX_DETAILS_BYTES``."""
    cleaned = _clean_mapping(details or {}, 0)
    truncated = False

    def size() -> int:
        return len(json.dumps({**cleaned, "truncated": True}, separators=(",", ":")))

    while cleaned and size() > MAX_DETAILS_BYTES:
        cleaned.pop(next(reversed(cleaned)))
        truncated = True
    if truncated:
        cleaned["truncated"] = True
    return cleaned


def _detector(value: str) -> str:
    return value if _DETECTOR.fullmatch(value) else "unknown"


async def record_security_event(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    user_id: UUID | None,
    category: Category,
    source: Source,
    severity: Severity,
    detector: str,
    details: Mapping[str, Any] | None,
    run_id: UUID | None = None,
) -> None:
    """Insert one sanitized event in the caller's transaction (raises on failure)."""
    if category not in CATEGORIES:
        raise ValueError("unknown security event category")
    if source not in SOURCES:
        raise ValueError("unknown security event source")
    if severity not in SEVERITIES:
        raise ValueError("unknown security event severity")
    # Plain SQL without RETURNING: members may insert but only owners may read the table,
    # so an ORM insert (which returns the generated id) would fail RLS for everyone else.
    await session.execute(
        _INSERT,
        {
            "workspace_id": workspace_id,
            "user_id": user_id,
            "run_id": run_id,
            "category": category,
            "source": source,
            "severity": severity,
            "detector": _detector(detector),
            "details": json.dumps(sanitize_details(details), separators=(",", ":")),
        },
    )
    logger.info(
        "security event recorded",
        extra={"category": category, "source": source, "severity": severity},
    )


async def record_security_event_quietly(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    user_id: UUID | None,
    category: Category,
    source: Source,
    severity: Severity,
    detector: str,
    details: Mapping[str, Any] | None,
    run_id: UUID | None = None,
) -> bool:
    """Like :func:`record_security_event` in a savepoint; returns ``False`` on any failure.

    The caller's transaction stays usable. Only the error class is logged (driver errors can
    embed statement parameters).
    """
    try:
        async with session.begin_nested():
            await record_security_event(
                session,
                workspace_id=workspace_id,
                user_id=user_id,
                category=category,
                source=source,
                severity=severity,
                detector=detector,
                details=details,
                run_id=run_id,
            )
    except Exception as exc:  # noqa: BLE001 - recording must not break the caller
        logger.warning(
            "security event not recorded",
            extra={"error_type": type(exc).__name__, "category": category, "source": source},
        )
        return False
    return True


def severity_for(score: float) -> Severity:
    """Map a screening score to a severity (shared by the screening hooks)."""
    if score >= 0.9:
        return "high"
    if score >= 0.6:
        return "medium"
    return "low"
