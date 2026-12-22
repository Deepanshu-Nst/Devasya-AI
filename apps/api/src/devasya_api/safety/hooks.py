"""Screening hooks used by the Ask pipeline and the MCP client (security events).

Each hook records at most one ``prompt_injection`` event per request or tool call, in its
own short tenant transaction as the initiating user (``devasya_app``, RLS: the user must be
a current member). Recording is best effort: a failure is logged by class and never fails
the answer or the tool call.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from devasya_api.ask.context import ScreeningSummary
from devasya_api.db.rls import set_request_context
from devasya_api.safety.events import record_security_event, severity_for

logger = logging.getLogger("devasya_api.safety")


async def _record(
    factory: async_sessionmaker[AsyncSession],
    user_id: UUID,
    workspace_id: UUID,
    *,
    source: Any,
    score: float,
    detector: str,
    details: dict[str, Any],
    run_id: UUID | None = None,
) -> bool:
    try:
        async with factory() as session, session.begin():
            await set_request_context(session, user_id)
            await record_security_event(
                session,
                workspace_id=workspace_id,
                user_id=user_id,
                category="prompt_injection",
                source=source,
                severity=severity_for(score),
                detector=detector,
                details=details,
                run_id=run_id,
            )
    except Exception as exc:  # noqa: BLE001 - best effort, never breaks the caller
        logger.warning(
            "security event not recorded",
            extra={"error_type": type(exc).__name__, "source": source},
        )
        return False
    return True


async def record_ask_screening(
    factory: async_sessionmaker[AsyncSession],
    user_id: UUID,
    workspace_id: UUID,
    summary: ScreeningSummary,
    *,
    message_id: UUID | None = None,
) -> bool:
    """One event per Ask request when at least one evidence block was flagged."""
    if summary.flagged == 0:
        return False
    details: dict[str, Any] = {
        "flagged_blocks": summary.flagged,
        "screened_blocks": summary.screened,
        "redacted_blocks": summary.redacted,
        "max_score": summary.max_score,
        "categories": list(summary.categories),
        "action": "redact" if summary.redacted else "flag",
    }
    if message_id is not None:
        details["turn_id"] = message_id  # the assistant message id
    return await _record(
        factory,
        user_id,
        workspace_id,
        source="ask",
        score=summary.max_score,
        detector=summary.detector,
        details=details,
    )


async def record_mcp_client_screening(
    factory: async_sessionmaker[AsyncSession],
    user_id: UUID,
    workspace_id: UUID,
    *,
    connection_id: UUID,
    tool: str,
    score: float,
    categories: Sequence[str],
    redacted: bool,
    detector: str,
    run_id: UUID | None = None,
) -> bool:
    """One event per external tool result that was flagged."""
    return await _record(
        factory,
        user_id,
        workspace_id,
        source="mcp_client",
        score=score,
        detector=detector,
        details={
            "connection_id": connection_id,
            "tool": tool,
            "max_score": score,
            "categories": list(categories),
            "action": "redact" if redacted else "flag",
        },
        run_id=run_id,
    )
