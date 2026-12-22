"""Harness for the indexing / retrieval / search integration tests (real Postgres + Redis).

Tenants and pages are created through the real API. Blocks are seeded as ``devasya_collab``
exactly like the collab projection does (contract section 4): rows, ``page_index_status``
(pending) and a ``page.projection.updated`` outbox event, in one transaction. State is read
back as ``devasya_worker``. Embeddings use the deterministic hash test double unless a test
asks for the real local models.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

import pytest
from arq.connections import ArqRedis, RedisSettings, create_pool
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from devasya_api.core.config import Settings
from devasya_api.knowledge.providers import AsyncEmbedder, AsyncReranker, build_embedder
from devasya_api.workers.events import Handler, default_handlers
from devasya_api.workers.jobs import process_outbox_event
from devasya_api.workers.relay import OutboxRelay
from tests.integration.conftest import Actor, Api

BLOCK_NAMESPACE = uuid.UUID("3d6f0a52-8c1e-4b7a-9f2d-6a1b0c9e7d44")


def block_uuid(page_id: UUID | str, source_block_id: str) -> UUID:
    return uuid.uuid5(BLOCK_NAMESPACE, f"{page_id}:{source_block_id}")


@dataclass(frozen=True)
class BlockSpec:
    source_id: str
    text: str
    block_type: str = "paragraph"
    heading_path: tuple[str, ...] = ()


class FakeReranker:
    """Scores a passage by how many ``keywords`` it contains (deterministic)."""

    model_key = "fake-reranker@1"

    def __init__(self, keywords: Sequence[str]) -> None:
        self.keywords = [k.lower() for k in keywords]
        self.calls = 0

    def score(self, query: str, passages: Sequence[str]) -> list[float]:
        self.calls += 1
        return [float(sum(k in p.lower() for k in self.keywords)) for p in passages]


def fake_reranker(keywords: Sequence[str]) -> AsyncReranker:
    return AsyncReranker(FakeReranker(keywords))


@dataclass
class Tenant:
    owner: Actor
    workspace_id: UUID
    pages: dict[str, UUID] = field(default_factory=dict)


class KnowledgeEnv:
    def __init__(
        self,
        settings: Settings,
        app_engine: AsyncEngine,
        worker_engine: AsyncEngine,
        collab_engine: AsyncEngine,
        api: Api,
    ) -> None:
        self.settings = settings
        self.api = api
        self.collab = collab_engine
        self.worker_engine = worker_engine
        self.worker_sessions = async_sessionmaker(worker_engine, expire_on_commit=False)
        self.redis: ArqRedis
        self.embedder: AsyncEmbedder | None = build_embedder(settings)
        self.revisions: dict[UUID, int] = {}

    # ------------------------------------------------------------------ tenants / pages
    async def tenant(self, actor: Actor, pages: Mapping[str, Sequence[BlockSpec]]) -> Tenant:
        boot = await self.api.bootstrap(actor)
        tenant = Tenant(actor, UUID(boot["default_workspace_id"]))
        for title, blocks in pages.items():
            page = await self.api.create_page(actor, tenant.workspace_id, title=title)
            tenant.pages[title] = UUID(page["id"])
            if blocks:
                await self.project(tenant, title, blocks)
        return tenant

    async def project(
        self,
        tenant: Tenant,
        title: str,
        blocks: Sequence[BlockSpec],
        *,
        revision: int | None = None,
        event: bool = True,
    ) -> UUID | None:
        """Write a projection like collab does. Returns the outbox event id."""
        page_id = tenant.pages[title]
        revision = revision or self.revisions.get(page_id, 0) + 1
        self.revisions[page_id] = max(self.revisions.get(page_id, 0), revision)
        event_id = uuid.uuid4()
        async with self.collab.begin() as conn:
            existing = {
                row.source_block_id: (row.content_hash, row.source_revision)
                for row in await conn.execute(
                    text(
                        "SELECT source_block_id, content_hash, source_revision FROM blocks "
                        "WHERE page_id = :p"
                    ),
                    {"p": page_id},
                )
            }
            for ordinal, spec in enumerate(blocks):
                context = " / ".join(spec.heading_path)
                digest = hashlib.sha256(
                    json.dumps([spec.block_type, spec.text, context]).encode()
                ).digest()
                prior = existing.get(spec.source_id)
                if prior is not None and bytes(prior[0]) == digest:
                    await conn.execute(
                        text("UPDATE blocks SET ordinal = :o WHERE id = :id"),
                        {"o": ordinal, "id": block_uuid(page_id, spec.source_id)},
                    )
                    continue
                if prior is None:
                    statement = text(
                        "INSERT INTO blocks (id, workspace_id, page_id, source_block_id, "
                        "block_type, text, heading_path, heading_context, ordinal, depth, "
                        "position, content_hash, source_revision) VALUES (:id, :w, :p, :sid, "
                        ":bt, :text, :hp, :hc, :o, 0, :o, :h, :rev)"
                    )
                else:
                    statement = text(
                        "UPDATE blocks SET block_type = :bt, text = :text, heading_path = :hp, "
                        "heading_context = :hc, ordinal = :o, position = :o, "
                        "content_hash = :h, source_revision = :rev WHERE id = :id"
                    )
                await conn.execute(
                    statement,
                    {
                        "id": block_uuid(page_id, spec.source_id),
                        "w": tenant.workspace_id,
                        "p": page_id,
                        "sid": spec.source_id,
                        "bt": spec.block_type,
                        "text": spec.text,
                        "hp": list(spec.heading_path),
                        "hc": context,
                        "o": ordinal,
                        "h": digest,
                        "rev": revision,
                    },
                )
            keep = [block_uuid(page_id, s.source_id) for s in blocks]
            await conn.execute(
                text("DELETE FROM blocks WHERE page_id = :p AND NOT (id = ANY(:keep))"),
                {"p": page_id, "keep": keep},
            )
            known = (
                await conn.execute(
                    text("SELECT 1 FROM page_index_status WHERE page_id = :p"), {"p": page_id}
                )
            ).first()
            if known is None:
                status_sql = text(
                    "INSERT INTO page_index_status (page_id, workspace_id, status, "
                    "projected_revision, block_count) VALUES (:p, :w, 'pending', :rev, :n)"
                )
            else:
                status_sql = text(
                    "UPDATE page_index_status SET status = 'pending', "
                    "projected_revision = :rev, block_count = :n, failed_stage = NULL, "
                    "last_error = NULL WHERE page_id = :p AND workspace_id = :w"
                )
            await conn.execute(
                status_sql,
                {"p": page_id, "w": tenant.workspace_id, "rev": revision, "n": len(blocks)},
            )
            if event:
                await conn.execute(
                    text(
                        "INSERT INTO outbox_events (id, workspace_id, actor_user_id, "
                        "aggregate_type, aggregate_id, event_type, payload) VALUES (:id, :w, "
                        "NULL, 'page', :p, 'page.projection.updated', CAST(:payload AS jsonb))"
                    ),
                    {
                        "id": event_id,
                        "w": tenant.workspace_id,
                        "p": page_id,
                        "payload": json.dumps(
                            {
                                "v": 1,
                                "page_id": str(page_id),
                                "revision": revision,
                                "block_count": len(blocks),
                            }
                        ),
                    },
                )
        return event_id if event else None

    # ------------------------------------------------------------------ worker path
    def handlers(self, embedder: AsyncEmbedder | None = None) -> dict[str, Handler]:
        return default_handlers(embedder=embedder or self.embedder, settings=self.settings)

    def job_ctx(self, handlers: dict[str, Handler] | None = None) -> dict[str, Any]:
        return {
            "settings": self.settings,
            "session_factory": self.worker_sessions,
            "handlers": handlers or self.handlers(),
        }

    def relay(self, tenant: Tenant) -> OutboxRelay:
        return OutboxRelay(
            self.worker_sessions, self.redis, self.settings, scope=[tenant.workspace_id]
        )

    async def process(
        self, event_id: UUID | None, handlers: dict[str, Handler] | None = None
    ) -> str:
        assert event_id is not None
        return await process_outbox_event(self.job_ctx(handlers), str(event_id))

    async def index_all(self, tenant: Tenant) -> None:
        """Process every pending event of the tenant through the job entry point."""
        async with self.worker_sessions() as session:
            ids = [
                row[0]
                for row in await session.execute(
                    text(
                        "SELECT id FROM outbox_events WHERE workspace_id = :w "
                        "AND processed_at IS NULL AND dead_lettered_at IS NULL "
                        "AND event_type IN ('page.projection.updated', 'page.index.requested') "
                        "ORDER BY created_at, id"
                    ),
                    {"w": tenant.workspace_id},
                )
            ]
        for event_id in ids:
            await self.process(event_id)

    # ------------------------------------------------------------------ read back
    async def embeddings(self, page_id: UUID) -> list[dict[str, Any]]:
        async with self.worker_sessions() as session:
            rows = await session.execute(
                text(
                    "SELECT block_id, model_key, model_name, model_revision, dimensions, "
                    "source_revision, content_hash, updated_at FROM block_embeddings "
                    "WHERE page_id = :p ORDER BY block_id"
                ),
                {"p": page_id},
            )
            return [dict(r._mapping) for r in rows]

    async def status(self, page_id: UUID) -> dict[str, Any]:
        async with self.worker_sessions() as session:
            row = (
                await session.execute(
                    text(
                        "SELECT status, projected_revision, indexed_revision, embedding_model, "
                        "block_count, embedded_count, attempts, failed_stage, last_error, "
                        "indexed_at FROM page_index_status WHERE page_id = :p"
                    ),
                    {"p": page_id},
                )
            ).one()
            return dict(row._mapping)

    async def event_state(self, event_id: UUID) -> dict[str, Any]:
        async with self.worker_sessions() as session:
            row = (
                await session.execute(
                    text(
                        "SELECT attempts, processed_at IS NOT NULL AS processed, "
                        "dead_lettered_at IS NOT NULL AS dead, last_error "
                        "FROM outbox_events WHERE id = :i"
                    ),
                    {"i": event_id},
                )
            ).one()
            return dict(row._mapping)

    async def make_due(self, event_id: UUID) -> None:
        async with self.worker_sessions() as session, session.begin():
            await session.execute(
                text(
                    "UPDATE outbox_events SET available_at = now() - interval '1 second' "
                    "WHERE id = :i"
                ),
                {"i": event_id},
            )

    async def archive_page(self, tenant: Tenant, title: str) -> None:
        r = await self.api.delete(
            tenant.owner, f"/workspaces/{tenant.workspace_id}/pages/{tenant.pages[title]}"
        )
        assert r.status_code == 204, r.text

    async def search(self, actor: Actor, workspace_id: UUID, query: str, **body: Any) -> Any:
        return await self.api.post(
            actor, f"/workspaces/{workspace_id}/search", {"query": query, **body}
        )


@pytest.fixture
async def kenv(
    app: FastAPI,
    api: Api,
    settings: Settings,
    worker_engine: AsyncEngine,
    app_engine: AsyncEngine,
    collab_engine: AsyncEngine,
) -> AsyncIterator[KnowledgeEnv]:
    hashed = settings.model_copy(
        update={
            "embedding_provider": "hash",
            "arq_queue_name": f"devasya:test:{uuid.uuid4().hex}",
            "outbox_max_attempts": 3,
            "outbox_retry_base_seconds": 0.05,
            "outbox_retry_max_seconds": 0.2,
            "outbox_poll_interval_seconds": 0.05,
            "embedding_batch_size": 4,
        }
    )
    env = KnowledgeEnv(hashed, app_engine, worker_engine, collab_engine, api)
    app.state.settings = hashed
    app.state.embedder = env.embedder
    app.state.reranker = None
    env.redis = await create_pool(RedisSettings.from_dsn(hashed.redis_url.get_secret_value()))
    try:
        yield env
    finally:
        await env.redis.delete(hashed.arq_queue_name)
        await env.redis.aclose()


CORPUS_A: dict[str, list[BlockSpec]] = {
    "Search architecture": [
        BlockSpec("s0", "Hybrid retrieval", "heading"),
        BlockSpec(
            "s1",
            "Reciprocal rank fusion merges the lexical ranking and the vector ranking.",
            heading_path=("Hybrid retrieval",),
        ),
        BlockSpec(
            "s2",
            "Cross encoder reranking improves precision of the final results.",
            heading_path=("Hybrid retrieval",),
        ),
        BlockSpec(
            "s3",
            "PostgreSQL full text search uses a generalized inverted index.",
            heading_path=("Hybrid retrieval",),
        ),
    ],
    "Cooking notes": [
        BlockSpec("c1", "Boil the pasta in salted water for ten minutes."),
        BlockSpec("c2", "Tomato sauce needs garlic and fresh basil."),
    ],
    "Budget": [BlockSpec("f1", "The quarterly budget review is scheduled for March.")],
}

CORPUS_B: dict[str, list[BlockSpec]] = {
    "Zebra plans": [
        BlockSpec("z1", "Zebra migration secret plan with reciprocal rank fusion."),
        BlockSpec("z2", "Budget for zebra tomato sauce."),
    ],
}


@dataclass
class Corpus:
    a: Tenant
    b: Tenant


async def seed_corpus(env: KnowledgeEnv, make_actor: Any) -> Corpus:
    """Two indexed tenants with a small, fixed corpus."""
    a = await env.tenant(make_actor("Alice"), CORPUS_A)
    b = await env.tenant(make_actor("Bob"), CORPUS_B)
    await env.index_all(a)
    await env.index_all(b)
    return Corpus(a, b)
