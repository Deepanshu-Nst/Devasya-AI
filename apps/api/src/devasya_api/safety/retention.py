"""Data retention job: delete operational records older than ``RETENTION_*_DAYS``.

``run_retention(ctx)`` is an ARQ job for the outbox worker (registered as a cron job by the
coordinator in ``workers/settings.py``). It uses the worker's session factory
(``devasya_worker``), which may delete these tables and read only their ids and timestamps
(migration 0007):

| table              | age column                      | setting                            |
| ------------------ | ------------------------------- | ---------------------------------- |
| agent_run_events   | created_at                      | RETENTION_AGENT_EVENTS_DAYS        |
| tool_invocations   | created_at                      | RETENTION_TOOL_INVOCATIONS_DAYS    |
| voice_sessions     | coalesce(ended_at, started_at)  | RETENTION_VOICE_SESSIONS_DAYS      |
| security_events    | created_at                      | RETENTION_SECURITY_EVENTS_DAYS     |

``0`` keeps a table forever. Rows go in batches (one short transaction each) so a large
backlog never holds long locks. Only counts are logged.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from devasya_api.core.config import Settings, get_settings

logger = logging.getLogger("devasya_api.safety.retention")

BATCH_SIZE = 1000
MAX_BATCHES_PER_TABLE = 500


@dataclass(frozen=True, slots=True)
class RetentionRule:
    table: str
    age_column: str  # SQL expression over columns the worker may read
    setting: str
    id_type: str  # for the test-scope id filter


RULES: tuple[RetentionRule, ...] = (
    RetentionRule("agent_run_events", "created_at", "retention_agent_events_days", "bigint"),
    RetentionRule("tool_invocations", "created_at", "retention_tool_invocations_days", "uuid"),
    RetentionRule(
        "voice_sessions",
        "coalesce(ended_at, started_at)",
        "retention_voice_sessions_days",
        "uuid",
    ),
    RetentionRule("security_events", "created_at", "retention_security_events_days", "bigint"),
)


def _statement(rule: RetentionRule, restricted: bool) -> Any:
    scope = f" AND id = ANY(CAST(:ids AS {rule.id_type}[]))" if restricted else ""
    # Identifiers come from the RULES constant above, never from input.
    return text(
        f"DELETE FROM {rule.table} WHERE id IN ("  # noqa: S608
        f"SELECT id FROM {rule.table} WHERE {rule.age_column} < :cutoff{scope} "
        f"ORDER BY id LIMIT :batch)"
    )


async def apply_retention(
    factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    *,
    now: datetime | None = None,
    restrict_ids: Mapping[str, Sequence[Any]] | None = None,
    batch_size: int = BATCH_SIZE,
) -> dict[str, int]:
    """Delete expired rows; returns deleted counts per table (``-1`` = retention disabled).

    ``restrict_ids`` limits each table to the given ids (tests use it so they only ever
    touch their own rows in a shared database); tables missing from it are skipped.
    """
    moment = now or datetime.now(UTC)
    counts: dict[str, int] = {}
    for rule in RULES:
        days = int(getattr(settings, rule.setting))
        if days <= 0:
            counts[rule.table] = -1
            continue
        if restrict_ids is not None and rule.table not in restrict_ids:
            continue
        params: dict[str, Any] = {"cutoff": moment - timedelta(days=days), "batch": batch_size}
        if restrict_ids is not None:
            params["ids"] = [
                str(i) if rule.id_type == "uuid" else int(i) for i in restrict_ids[rule.table]
            ]
        statement = _statement(rule, restrict_ids is not None)
        total = 0
        for _ in range(MAX_BATCHES_PER_TABLE):
            async with factory() as session, session.begin():
                result = await session.execute(statement, params)
            deleted = int(result.rowcount or 0)  # type: ignore[attr-defined]
            total += deleted
            if deleted < batch_size:
                break
        counts[rule.table] = total
    return counts


async def run_retention(ctx: dict[str, Any]) -> dict[str, int]:
    """ARQ job: apply every retention rule with the worker's session factory."""
    settings: Settings = ctx.get("settings") or get_settings()
    factory: async_sessionmaker[AsyncSession] = ctx["session_factory"]
    counts = await apply_retention(factory, settings)
    logger.info("retention applied", extra={f"deleted_{k}": v for k, v in counts.items()})
    return counts
