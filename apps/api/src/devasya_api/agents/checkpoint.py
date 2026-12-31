"""LangGraph checkpoint storage on Postgres (schema ``agent_checkpoint``).

The tables are created by Alembic migration 0006 (a static copy of the saver's
``MIGRATIONS``). ``AsyncPostgresSaver.setup()`` must never run here: the worker role has no
DDL privileges and the migration owns the schema. Instead the worker verifies at startup that
the installed saver still expects exactly the schema versions the migration recorded.

The connection uses the ``devasya_worker`` credentials (converted from the SQLAlchemy URL) and
``options=-c search_path=agent_checkpoint``, so the saver's unqualified table names resolve to
the checkpoint schema only.
"""

from __future__ import annotations

import logging
from typing import Any

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.checkpoint.postgres.base import BasePostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool
from sqlalchemy.engine import make_url

from devasya_api.core.config import Settings

logger = logging.getLogger("devasya_api.agents.checkpoint")

CHECKPOINT_SCHEMA = "agent_checkpoint"
# Must equal ``CHECKPOINT_SCHEMA_VERSIONS`` in migrations/versions/0006_agents_mcp_voice.py
# and ``len(langgraph.checkpoint.postgres.base.MIGRATIONS)``; tests pin all three.
CHECKPOINT_SCHEMA_VERSIONS = 10


class CheckpointSchemaError(RuntimeError):
    """The installed saver and the migrated schema disagree."""


def psycopg_conninfo(sqlalchemy_url: str) -> str:
    """``postgresql+asyncpg://...`` -> ``postgresql://...`` (psycopg). Contains the password:
    never log it."""
    return (
        make_url(sqlalchemy_url).set(drivername="postgresql").render_as_string(hide_password=False)
    )


def verify_saver_version() -> None:
    """Fail fast when a dependency upgrade changed the saver's schema expectations."""
    installed = len(BasePostgresSaver.MIGRATIONS)
    if installed != CHECKPOINT_SCHEMA_VERSIONS:
        raise CheckpointSchemaError(
            f"langgraph-checkpoint-postgres expects {installed} schema versions, the migration "
            f"recorded {CHECKPOINT_SCHEMA_VERSIONS}; add an Alembic migration before upgrading"
        )


async def open_checkpointer(
    settings: Settings, *, max_size: int
) -> tuple[AsyncConnectionPool[Any], AsyncPostgresSaver]:
    """Open the pool and the saver (no ``setup()``). Caller closes the pool."""
    verify_saver_version()
    pool: AsyncConnectionPool[Any] = AsyncConnectionPool(
        psycopg_conninfo(settings.worker_database_url.get_secret_value()),
        min_size=1,
        max_size=max_size,
        open=False,
        kwargs={
            "autocommit": True,
            "prepare_threshold": 0,
            "row_factory": dict_row,
            "options": f"-c search_path={CHECKPOINT_SCHEMA}",
        },
        name="agent-checkpoints",
    )
    await pool.open(wait=True, timeout=15)
    try:
        await _verify_database(pool)
    except BaseException:
        await pool.close()
        raise
    return pool, AsyncPostgresSaver(pool)


async def _verify_database(pool: AsyncConnectionPool[Any]) -> None:
    async with pool.connection() as conn:
        cursor = await conn.execute(
            "SELECT count(*) AS n, max(v) AS top FROM checkpoint_migrations"
        )
        row = await cursor.fetchone()
    count = int(row["n"]) if row else 0
    top = row["top"] if row else None
    if count != CHECKPOINT_SCHEMA_VERSIONS or top != CHECKPOINT_SCHEMA_VERSIONS - 1:
        raise CheckpointSchemaError(
            f"{CHECKPOINT_SCHEMA}.checkpoint_migrations holds {count} versions, "
            f"expected {CHECKPOINT_SCHEMA_VERSIONS}; run the Alembic migrations"
        )
