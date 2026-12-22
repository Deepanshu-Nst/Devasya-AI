"""Shared harness for the outbox integration tests (real Postgres and Redis).

Data is created through ``devasya_app`` inside a user-context transaction, exactly as the
API does, with fresh random UUIDs. State is read back as ``devasya_worker`` and only for
the harness's own events. Each harness uses a unique ARQ queue name and scopes its relay to
its own workspace so concurrent suites never claim each other's events.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import pytest
from arq.connections import ArqRedis, RedisSettings, create_pool
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from devasya_api.core.config import Settings
from devasya_api.workers.events import Handler, default_handlers
from devasya_api.workers.relay import OutboxRelay


@dataclass(frozen=True, slots=True)
class EventState:
    attempts: int
    available_in_future: bool
    claimed: bool
    processed: bool
    dead_lettered: bool
    last_error: str | None
    receipts: int


class Harness:
    def __init__(self, settings: Settings, app: AsyncEngine, worker: AsyncEngine) -> None:
        self.settings = settings
        self.app_engine = app
        self.worker_engine = worker
        self.worker_sessions = async_sessionmaker(worker, expire_on_commit=False)
        self.user_id = uuid.uuid4()
        self.workspace_id = uuid.uuid4()
        self.redis: ArqRedis
        self._seeded = False

    def relay(self, redis: ArqRedis | None = None) -> OutboxRelay:
        return OutboxRelay(
            self.worker_sessions, redis or self.redis, self.settings, scope=[self.workspace_id]
        )

    def job_ctx(self, handlers: dict[str, Handler] | None = None) -> dict[str, Any]:
        return {
            "settings": self.settings,
            "session_factory": self.worker_sessions,
            "handlers": handlers or default_handlers(),
        }

    async def _seed_tenant(self, session: AsyncSession) -> None:
        await session.execute(text("INSERT INTO users (id) VALUES (:u)"), {"u": self.user_id})
        await session.execute(
            text(
                "INSERT INTO workspaces (id, name, slug, owner_user_id) "
                "VALUES (:w, 'outbox test', :slug, :u)"
            ),
            {"w": self.workspace_id, "slug": f"ob-{self.workspace_id.hex}", "u": self.user_id},
        )
        await session.execute(
            text("INSERT INTO memberships (workspace_id, user_id, role) VALUES (:w, :u, 'owner')"),
            {"w": self.workspace_id, "u": self.user_id},
        )

    async def insert_event(
        self,
        event_type: str = "page.created",
        payload: dict[str, Any] | None = None,
        *,
        aggregate_id: uuid.UUID | None = None,
        commit: bool = True,
    ) -> uuid.UUID:
        """Insert one outbox row as the API would (same transaction as a mutation)."""
        aggregate = aggregate_id or uuid.uuid4()
        event_id = uuid.uuid4()
        body = (
            payload
            if payload is not None
            else {"v": 1, "page_id": str(aggregate), "parent_page_id": None}
        )
        session = AsyncSession(self.app_engine, expire_on_commit=False)
        try:
            await session.begin()
            await session.execute(
                text("SELECT set_config('app.user_id', :u, true)"), {"u": str(self.user_id)}
            )
            if not self._seeded:
                await self._seed_tenant(session)
            await session.execute(
                text(
                    "INSERT INTO outbox_events (id, workspace_id, actor_user_id, aggregate_type,"
                    " aggregate_id, event_type, payload) VALUES (:id, :w, :u, 'page', :agg,"
                    " :type, CAST(:payload AS jsonb))"
                ),
                {
                    "id": event_id,
                    "w": self.workspace_id,
                    "u": self.user_id,
                    "agg": aggregate,
                    "type": event_type,
                    "payload": json.dumps(body),
                },
            )
            if commit:
                await session.commit()
                self._seeded = True
            else:
                await session.rollback()
        finally:
            await session.close()
        return event_id

    async def state(self, event_id: uuid.UUID) -> EventState | None:
        async with self.worker_sessions() as session:
            row = (
                await session.execute(
                    text(
                        "SELECT attempts, available_at > now() AS future, claimed_at IS NOT NULL"
                        " AS claimed, processed_at IS NOT NULL AS processed,"
                        " dead_lettered_at IS NOT NULL AS dead, last_error,"
                        " (SELECT count(*) FROM outbox_event_receipts r WHERE r.event_id = e.id)"
                        " AS receipts FROM outbox_events e WHERE id = :id"
                    ),
                    {"id": event_id},
                )
            ).first()
        if row is None:
            return None
        return EventState(*row)

    async def update(self, event_id: uuid.UUID, assignment: str) -> None:
        """Adjust queue metadata (worker role may update these columns only)."""
        async with self.worker_sessions() as session, session.begin():
            await session.execute(
                text(f"UPDATE outbox_events SET {assignment} WHERE id = :id"),  # noqa: S608
                {"id": event_id},
            )

    async def make_due(self, event_id: uuid.UUID) -> None:
        await self.update(event_id, "available_at = now() - interval '1 second'")


@pytest.fixture
async def harness() -> AsyncIterator[Harness]:
    base = Settings(_env_file=None)  # never read a developer's apps/api/.env
    settings = base.model_copy(
        update={
            "arq_queue_name": f"devasya:test:{uuid.uuid4().hex}",
            "outbox_max_attempts": 3,
            "outbox_retry_base_seconds": 0.05,
            "outbox_retry_max_seconds": 0.2,
            "outbox_poll_interval_seconds": 0.05,
        }
    )
    app = create_async_engine(base.database_url.get_secret_value())
    worker = create_async_engine(base.worker_database_url.get_secret_value())
    h = Harness(settings, app, worker)
    h.redis = await create_pool(RedisSettings.from_dsn(base.redis_url.get_secret_value()))
    try:
        yield h
    finally:
        await h.redis.delete(settings.arq_queue_name)
        await h.redis.aclose()
        await app.dispose()
        await worker.dispose()
