"""Shared fixtures for the real-Postgres suite.

Data is created through the real API (signed test JWTs, ES256 keys generated at runtime) or
through ``devasya_app`` with ``app.user_id`` set, exactly like the application does. Every
test uses fresh random UUIDs and asserts only on its own rows.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from devasya_api.auth.dependencies import build_auth_verifier
from devasya_api.core.config import Settings
from devasya_api.db.rls import set_request_context
from devasya_api.main import create_app
from tests.unit.jwt_support import JwksServer, SigningKey, claims_for, make_ec_key, sign

API = "/api/v1"


@dataclass
class Actor:
    user_id: UUID
    name: str
    token: str

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}


class Api:
    """Thin typed wrapper around the HTTP client."""

    def __init__(self, client: AsyncClient) -> None:
        self.client = client

    async def get(self, actor: Actor, path: str, **params: Any) -> Response:
        return await self.client.get(API + path, headers=actor.headers, params=params or None)

    async def post(self, actor: Actor, path: str, body: Any = None) -> Response:
        return await self.client.post(API + path, headers=actor.headers, json=body)

    async def patch(self, actor: Actor, path: str, body: Any) -> Response:
        return await self.client.patch(API + path, headers=actor.headers, json=body)

    async def delete(self, actor: Actor, path: str) -> Response:
        return await self.client.delete(API + path, headers=actor.headers)

    async def bootstrap(self, actor: Actor) -> dict[str, Any]:
        r = await self.post(actor, "/me/bootstrap")
        assert r.status_code == 200, r.text
        body: dict[str, Any] = r.json()
        return body

    async def create_page(
        self, actor: Actor, workspace_id: UUID | str, **body: Any
    ) -> dict[str, Any]:
        r = await self.post(actor, f"/workspaces/{workspace_id}/pages", body)
        assert r.status_code == 201, r.text
        page: dict[str, Any] = r.json()
        return page


@pytest.fixture(scope="session")
def signing_key() -> SigningKey:
    return make_ec_key()


@pytest.fixture
def settings() -> Settings:
    # _env_file=None: a developer's apps/api/.env (live LLM key, Sentry DSN, local models)
    # must never leak into tests. Environment variables (CI, fresh-db-check) still apply.
    return Settings(_env_file=None, app_env="test", supabase_url="https://auth.devasya.test")


@pytest.fixture
def make_actor(signing_key: SigningKey) -> Any:
    def _make(name: str = "Person") -> Actor:
        uid = uuid4()
        claims = claims_for(uid, email=f"{uid.hex[:12]}@example.test")
        claims["user_metadata"] = {"full_name": name}
        return Actor(uid, name, sign(signing_key, claims))

    return _make


@pytest.fixture
async def app(settings: Settings, signing_key: SigningKey) -> AsyncIterator[FastAPI]:
    application = create_app(settings)
    application.state.auth_verifier = build_auth_verifier(
        settings, fetcher=JwksServer([signing_key])
    )
    async with application.router.lifespan_context(application):
        yield application


@pytest.fixture
async def api(app: FastAPI) -> AsyncIterator[Api]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield Api(client)


@pytest.fixture
async def app_engine(settings: Settings) -> AsyncIterator[AsyncEngine]:
    """Direct ``devasya_app`` connection (restricted role) for SQL-level assertions."""
    engine = create_async_engine(settings.database_url.get_secret_value())
    yield engine
    await engine.dispose()


@pytest.fixture
async def worker_engine(settings: Settings) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(settings.worker_database_url.get_secret_value())
    yield engine
    await engine.dispose()


# Local placeholder only (repository .env.example). The collab role writes the projection.
COLLAB_DATABASE_URL = os.environ.get(
    "TEST_COLLAB_DATABASE_URL",
    "postgresql+asyncpg://devasya_collab:devasya_collab_dev_password@localhost:5433/devasya",
)


@pytest.fixture
async def collab_engine() -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(COLLAB_DATABASE_URL)
    yield engine
    await engine.dispose()


@pytest.fixture
def as_user(app_engine: AsyncEngine) -> Any:
    """``async with as_user(uid) as session``: one transaction as devasya_app with context."""
    factory = async_sessionmaker(app_engine, expire_on_commit=False)

    @asynccontextmanager
    async def _open(user_id: UUID | None) -> AsyncIterator[AsyncSession]:
        async with factory() as session, session.begin():
            if user_id is not None:
                await set_request_context(session, user_id)
            yield session

    return _open


@pytest.fixture
def outbox(worker_engine: AsyncEngine) -> Any:
    """Read outbox rows as devasya_worker (SELECT only), filtered by workspace id."""

    async def _read(workspace_id: UUID | str) -> list[dict[str, Any]]:
        async with worker_engine.connect() as conn:
            rows = await conn.execute(
                text(
                    "SELECT event_type, aggregate_type, aggregate_id, actor_user_id, payload "
                    "FROM outbox_events WHERE workspace_id = :w ORDER BY created_at, id"
                ),
                {"w": str(workspace_id)},
            )
            return [dict(r._mapping) for r in rows]

    return _read


@dataclass
class World:
    """Two tenants plus an editor and a viewer in A's workspace."""

    a: Actor
    b: Actor
    editor: Actor
    viewer: Actor
    ws_a: UUID
    ws_b: UUID
    root_a: dict[str, Any]
    child_a: dict[str, Any]
    other_a: dict[str, Any]
    page_b: dict[str, Any]
    block_id: UUID


@pytest.fixture
async def world(api: Api, make_actor: Any, as_user: Any, collab_engine: AsyncEngine) -> World:
    a, b, editor, viewer = (make_actor(n) for n in ("Alice", "Bob", "Eddie", "Vera"))
    boot = {x.name: await api.bootstrap(x) for x in (a, b, editor, viewer)}
    ws_a = UUID(boot["Alice"]["default_workspace_id"])
    ws_b = UUID(boot["Bob"]["default_workspace_id"])
    root_a = await api.create_page(a, ws_a, title="A root", icon="📄")
    child_a = await api.create_page(a, ws_a, title="A child", parent_page_id=root_a["id"])
    other_a = await api.create_page(a, ws_a, title="A other")
    page_b = await api.create_page(b, ws_b, title="B root")
    block_id = uuid4()
    async with as_user(a.user_id) as s:
        for member, role in ((editor, "editor"), (viewer, "viewer")):
            await s.execute(
                text("INSERT INTO memberships (workspace_id, user_id, role) VALUES (:w, :u, :r)"),
                {"w": ws_a, "u": member.user_id, "r": role},
            )
    # Blocks are a projection written by the collab role only (migration 0004).
    async with collab_engine.begin() as s:
        await s.execute(
            text(
                "INSERT INTO blocks (id, workspace_id, page_id, block_type) "
                "VALUES (:id, :w, :p, 'paragraph')"
            ),
            {"id": block_id, "w": ws_a, "p": UUID(root_a["id"])},
        )
    return World(a, b, editor, viewer, ws_a, ws_b, root_a, child_a, other_a, page_b, block_id)
