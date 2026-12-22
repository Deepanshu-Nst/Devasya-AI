"""Run with ``pytest -m integration`` against docker compose (Postgres :5433, Redis :6379)."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from devasya_api.core.config import Settings
from devasya_api.db.engine import create_engine
from devasya_api.db.rls import set_request_context
from devasya_api.db.session import create_session_factory
from devasya_api.main import create_app

pytestmark = pytest.mark.integration


@pytest.fixture
def settings() -> Settings:
    return Settings(_env_file=None)  # never read a developer's apps/api/.env


async def test_postgres_and_extensions(settings: Settings) -> None:
    engine = create_engine(settings)
    try:
        async with engine.connect() as conn:
            rows = await conn.execute(text("SELECT extname FROM pg_extension"))
            names = {r[0] for r in rows}
    finally:
        await engine.dispose()
    assert {"vector", "pg_trgm", "citext"} <= names


async def test_app_role_is_restricted(settings: Settings) -> None:
    engine = create_engine(settings)
    try:
        async with engine.connect() as conn:
            row = (
                await conn.execute(
                    text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")
                )
            ).one()
    finally:
        await engine.dispose()
    assert (row[0], row[1]) == (False, False)


async def test_set_request_context_is_transaction_scoped(settings: Settings) -> None:
    import uuid

    uid, wid = uuid.uuid4(), uuid.uuid4()
    engine = create_engine(settings)
    try:
        factory = create_session_factory(engine)
        async with factory() as session, session.begin():
            await set_request_context(session, uid, wid)
            got = (
                await session.execute(
                    text(
                        "SELECT current_setting('app.user_id'), current_setting('app.workspace_id')"
                    )
                )
            ).one()
            assert (got[0], got[1]) == (str(uid), str(wid))
        async with factory() as session, session.begin():
            after = (
                await session.execute(text("SELECT current_setting('app.user_id', true)"))
            ).scalar_one()
            assert after in (None, "")
    finally:
        await engine.dispose()


async def test_redis_ping(settings: Settings) -> None:
    client: Redis = Redis.from_url(settings.redis_url.get_secret_value())
    try:
        assert await client.ping()
    finally:
        await client.aclose()


async def test_migration_role_connects(settings: Settings) -> None:
    engine = create_async_engine(settings.migration_database_url.get_secret_value())
    try:
        async with engine.connect() as conn:
            assert (await conn.execute(text("SELECT 1"))).scalar_one() == 1
    finally:
        await engine.dispose()


@pytest.fixture
async def live_client(settings: Settings) -> AsyncIterator[AsyncClient]:
    app = create_app(settings)
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c,
    ):
        yield c


async def test_ready_against_real_services(live_client: AsyncClient) -> None:
    r = await live_client.get("/health/ready")
    assert r.status_code == 200, r.text
    assert {c["name"] for c in r.json()["checks"]} == {"postgres", "pgvector", "redis"}
