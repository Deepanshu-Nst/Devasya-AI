# ruff: noqa: F811  (fixtures imported from the shared harness are redefined as arguments)
"""Indexing handler through the outbox/ARQ worker path (real Postgres and Redis)."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from typing import Any
from uuid import UUID

import pytest
from arq.worker import Worker
from sqlalchemy import text

from devasya_api.knowledge.hashing import HashEmbedder
from devasya_api.knowledge.providers import AsyncEmbedder, EmbedderInfo
from devasya_api.workers.jobs import process_outbox_event
from devasya_api.workers.settings import shutdown, startup
from tests.integration.conftest import Api
from tests.integration.knowledge_support import (
    BlockSpec,
    KnowledgeEnv,
    Tenant,
    block_uuid,
    kenv,  # noqa: F401
)

pytestmark = pytest.mark.integration

DOC = [
    BlockSpec("h1", "Retrieval design", "heading"),
    BlockSpec(
        "p1", "Hybrid search fuses lexical and vector rankings.", heading_path=("Retrieval design",)
    ),
    BlockSpec(
        "p2",
        "Reciprocal rank fusion needs no score calibration.",
        heading_path=("Retrieval design",),
    ),
    BlockSpec("p3", "Quarterly budget review happens in March."),
    BlockSpec("empty", "", "image"),
    BlockSpec(
        "p4", "Cross encoders rescore the top candidates.", heading_path=("Retrieval design",)
    ),
]


class CountingHash(HashEmbedder):
    def __init__(self, *, fail_on_call: int | None = None, error: Exception | None = None) -> None:
        super().__init__()
        self.document_calls = 0
        self.documents = 0
        self.fail_on_call = fail_on_call
        self.error = error

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        self.document_calls += 1
        if self.fail_on_call is not None and self.document_calls >= self.fail_on_call:
            raise self.error or RuntimeError("embedder exploded with SECRET-DOC-TEXT")
        self.documents += len(texts)
        return super().embed_documents(texts)


def counting(inner: CountingHash) -> AsyncEmbedder:
    return AsyncEmbedder(inner, EmbedderInfo("hash-test-double@v1", "hash-test-double", "v1", 384))


async def new_tenant(
    kenv: KnowledgeEnv, make_actor: Any, pages: dict[str, Sequence[BlockSpec]] | None = None
) -> Tenant:
    return await kenv.tenant(make_actor("Ida"), pages if pages is not None else {"Design": DOC})


async def test_projection_event_creates_embeddings_with_model_metadata(
    kenv: KnowledgeEnv, make_actor: Any
) -> None:
    t = await new_tenant(kenv, make_actor)
    page = t.pages["Design"]
    assert (await kenv.status(page))["status"] == "pending"
    await kenv.index_all(t)

    rows = await kenv.embeddings(page)
    assert len(rows) == 5  # the empty image block gets no embedding
    assert {r["block_id"] for r in rows} == {
        block_uuid(page, s) for s in ("h1", "p1", "p2", "p3", "p4")
    }
    for r in rows:
        assert r["model_key"] == "hash-test-double@v1"
        assert r["model_name"] == "hash-test-double"
        assert r["model_revision"] == "v1"
        assert r["dimensions"] == 384
        assert r["source_revision"] == 1
        assert len(bytes(r["content_hash"])) == 32
    status = await kenv.status(page)
    assert status["status"] == "indexed"
    assert status["indexed_revision"] == 1
    assert status["embedding_model"] == "hash-test-double@v1"
    assert status["embedded_count"] == 5
    assert status["indexed_at"] is not None
    assert status["last_error"] is None
    assert status["failed_stage"] is None


async def test_real_arq_worker_indexes_the_page(kenv: KnowledgeEnv, make_actor: Any) -> None:
    t = await new_tenant(kenv, make_actor)
    page = t.pages["Design"]
    await kenv.relay(t).poll_once()
    worker = Worker(
        functions=[process_outbox_event],
        queue_name=kenv.settings.arq_queue_name,
        redis_pool=kenv.redis,
        burst=True,
        handle_signals=False,
        keep_result=0,
        poll_delay=0.05,
        on_startup=startup,
        on_shutdown=shutdown,
        # The worker builds its own embedder from settings (hash provider here).
        ctx={"settings": kenv.settings, "relay_scope": [t.workspace_id]},
    )
    try:
        await asyncio.wait_for(worker.main(), 30)
    finally:
        await worker.close()
    assert (await kenv.status(page))["status"] == "indexed"
    assert len(await kenv.embeddings(page)) == 5


async def test_reprocessing_and_rebuild_never_duplicate_or_reembed(
    kenv: KnowledgeEnv, make_actor: Any
) -> None:
    t = await new_tenant(kenv, make_actor)
    page = t.pages["Design"]
    inner = CountingHash()
    handlers = kenv.handlers(counting(inner))
    event_id = (await _pending_event_ids(kenv, t))[0]
    assert await kenv.process(event_id, handlers) == "processed"
    before = await kenv.embeddings(page)
    embedded_once = inner.documents
    assert embedded_once == 5  # one real inference pass; the empty block is not embedded

    # Same event again: duplicate delivery only acknowledges.
    assert await kenv.process(event_id, handlers) == "already_finished"
    # A rebuild request re-checks every block by hash and embeds nothing.
    rebuild = await _request_rebuild(kenv, t, page)
    assert await kenv.process(rebuild, handlers) == "processed"

    after = await kenv.embeddings(page)
    assert inner.documents == embedded_once
    assert [(r["block_id"], r["updated_at"]) for r in after] == [
        (r["block_id"], r["updated_at"]) for r in before
    ]
    assert len(after) == 5
    assert (await kenv.status(page))["status"] == "indexed"


async def _pending_event_ids(kenv: KnowledgeEnv, t: Tenant) -> list[UUID]:
    async with kenv.worker_sessions() as s:
        rows = await s.execute(
            text(
                "SELECT id FROM outbox_events WHERE workspace_id = :w AND processed_at IS NULL "
                "AND dead_lettered_at IS NULL AND event_type = 'page.projection.updated' "
                "ORDER BY created_at, id"
            ),
            {"w": t.workspace_id},
        )
        return [r[0] for r in rows]


async def _request_rebuild(kenv: KnowledgeEnv, t: Tenant, page: UUID) -> UUID:
    import json
    import uuid

    event_id = uuid.uuid4()
    async with kenv.worker_sessions() as s, s.begin():
        await s.execute(
            text(
                "INSERT INTO outbox_events (id, workspace_id, actor_user_id, aggregate_type, "
                "aggregate_id, event_type, payload) VALUES (:id, :w, NULL, 'page', :p, "
                "'page.index.requested', CAST(:payload AS jsonb))"
            ),
            {
                "id": event_id,
                "w": t.workspace_id,
                "p": page,
                "payload": json.dumps({"v": 1, "page_id": str(page), "reason": "rebuild"}),
            },
        )
    return event_id


async def test_changed_block_is_reembedded_and_removed_block_is_deleted(
    kenv: KnowledgeEnv, make_actor: Any
) -> None:
    t = await new_tenant(kenv, make_actor)
    page = t.pages["Design"]
    await kenv.index_all(t)
    inner = CountingHash()
    edited = [
        s if s.source_id != "p3" else BlockSpec("p3", "Budget review moved to April.")
        for s in DOC
        if s.source_id != "p4"
    ]
    event = await kenv.project(t, "Design", edited)
    assert await kenv.process(event, kenv.handlers(counting(inner))) == "processed"

    rows = {r["block_id"]: r for r in await kenv.embeddings(page)}
    assert block_uuid(page, "p4") not in rows
    assert set(rows) == {block_uuid(page, s) for s in ("h1", "p1", "p2", "p3")}
    assert inner.documents == 1  # only the edited block
    assert rows[block_uuid(page, "p3")]["source_revision"] == 2
    assert rows[block_uuid(page, "p1")]["source_revision"] == 1  # unchanged: untouched
    status = await kenv.status(page)
    assert (status["indexed_revision"], status["embedded_count"]) == (2, 4)


async def test_block_made_empty_loses_its_embedding(kenv: KnowledgeEnv, make_actor: Any) -> None:
    t = await new_tenant(kenv, make_actor)
    page = t.pages["Design"]
    await kenv.index_all(t)
    edited = [s if s.source_id != "p3" else BlockSpec("p3", "") for s in DOC]
    await kenv.process(await kenv.project(t, "Design", edited))
    assert block_uuid(page, "p3") not in {r["block_id"] for r in await kenv.embeddings(page)}


async def test_unchanged_block_with_new_revision_only_bumps_source_revision(
    kenv: KnowledgeEnv, make_actor: Any
) -> None:
    t = await new_tenant(kenv, make_actor)
    page = t.pages["Design"]
    await kenv.index_all(t)
    # Make the projection re-stamp p1's revision without changing its hash-relevant content.
    async with kenv.collab.begin() as conn:
        await conn.execute(
            text("UPDATE blocks SET source_revision = 7 WHERE id = :id"),
            {"id": block_uuid(page, "p1")},
        )
        await conn.execute(
            text(
                "UPDATE page_index_status SET status = 'pending', projected_revision = 7 "
                "WHERE page_id = :p"
            ),
            {"p": page},
        )
    inner = CountingHash()
    rebuild = await _request_rebuild(kenv, t, page)
    assert await kenv.process(rebuild, kenv.handlers(counting(inner))) == "processed"
    assert inner.documents == 0
    rows = {r["block_id"]: r for r in await kenv.embeddings(page)}
    assert rows[block_uuid(page, "p1")]["source_revision"] == 7
    assert rows[block_uuid(page, "p2")]["source_revision"] == 1


async def test_stale_event_does_not_overwrite_newer_embeddings(
    kenv: KnowledgeEnv, make_actor: Any
) -> None:
    t = await new_tenant(kenv, make_actor, {"Design": []})
    page = t.pages["Design"]
    old_event = await kenv.project(t, "Design", [BlockSpec("a", "first version text")], revision=1)
    new_event = await kenv.project(t, "Design", [BlockSpec("a", "second version text")], revision=2)
    # The newer event is handled first, then the stale one arrives.
    assert await kenv.process(new_event) == "processed"
    after_new = await kenv.embeddings(page)
    assert await kenv.process(old_event) == "processed"
    after_old = await kenv.embeddings(page)

    assert len(after_old) == 1
    assert after_old[0]["source_revision"] == 2
    assert after_old[0]["content_hash"] == after_new[0]["content_hash"]
    assert after_old[0]["updated_at"] == after_new[0]["updated_at"]  # no rewrite at all
    status = await kenv.status(page)
    assert (status["status"], status["indexed_revision"]) == ("indexed", 2)


async def test_stale_event_first_indexes_the_latest_projection(
    kenv: KnowledgeEnv, make_actor: Any
) -> None:
    t = await new_tenant(kenv, make_actor, {"Design": []})
    page = t.pages["Design"]
    old_event = await kenv.project(t, "Design", [BlockSpec("a", "first version text")], revision=1)
    await kenv.project(t, "Design", [BlockSpec("a", "second version text")], revision=2)
    assert await kenv.process(old_event) == "processed"
    rows = await kenv.embeddings(page)
    assert [r["source_revision"] for r in rows] == [2]
    assert (await kenv.status(page))["indexed_revision"] == 2


async def test_upsert_guard_never_replaces_a_newer_embedding(
    kenv: KnowledgeEnv, make_actor: Any
) -> None:
    t = await new_tenant(kenv, make_actor)
    page = t.pages["Design"]
    await kenv.index_all(t)
    marker = b"\x01" * 32
    async with kenv.worker_sessions() as s, s.begin():
        await s.execute(
            text(
                "UPDATE block_embeddings SET source_revision = 9, content_hash = :h "
                "WHERE block_id = :b"
            ),
            {"h": marker, "b": block_uuid(page, "p1")},
        )
    rebuild = await _request_rebuild(kenv, t, page)
    assert await kenv.process(rebuild) == "processed"
    row = next(r for r in await kenv.embeddings(page) if r["block_id"] == block_uuid(page, "p1"))
    assert row["source_revision"] == 9
    assert bytes(row["content_hash"]) == marker


async def test_title_change_reindexes_but_icon_change_does_not(
    kenv: KnowledgeEnv, make_actor: Any, api: Api
) -> None:
    t = await new_tenant(kenv, make_actor)
    page = t.pages["Design"]
    await kenv.index_all(t)
    await _drain(kenv, t)
    before = {r["block_id"]: bytes(r["content_hash"]) for r in await kenv.embeddings(page)}

    r = await api.patch(t.owner, f"/workspaces/{t.workspace_id}/pages/{page}", {"icon": "📘"})
    assert r.status_code == 200
    inner = CountingHash()
    await _drain(kenv, t, counting(inner))
    assert inner.documents == 0

    r = await api.patch(t.owner, f"/workspaces/{t.workspace_id}/pages/{page}", {"title": "Renamed"})
    assert r.status_code == 200
    await _drain(kenv, t, counting(inner))
    after = {r["block_id"]: bytes(r["content_hash"]) for r in await kenv.embeddings(page)}
    assert inner.documents == 5  # every embedding input contains the title
    assert all(after[b] != before[b] for b in before)
    assert (await kenv.status(page))["status"] == "indexed"


async def _drain(kenv: KnowledgeEnv, t: Tenant, embedder: AsyncEmbedder | None = None) -> None:
    async with kenv.worker_sessions() as s:
        ids = [
            r[0]
            for r in await s.execute(
                text(
                    "SELECT id FROM outbox_events WHERE workspace_id = :w "
                    "AND processed_at IS NULL AND dead_lettered_at IS NULL "
                    "ORDER BY created_at, id"
                ),
                {"w": t.workspace_id},
            )
        ]
    handlers = kenv.handlers(embedder)
    for event_id in ids:
        assert await kenv.process(event_id, handlers) == "processed"


async def test_archived_page_is_skipped_and_acknowledged(
    kenv: KnowledgeEnv, make_actor: Any
) -> None:
    t = await new_tenant(kenv, make_actor)
    page = t.pages["Design"]
    await kenv.archive_page(t, "Design")
    inner = CountingHash()
    event = (await _pending_event_ids(kenv, t))[0]
    assert await kenv.process(event, kenv.handlers(counting(inner))) == "processed"
    assert inner.documents == 0
    assert await kenv.embeddings(page) == []
    assert (await kenv.event_state(event))["processed"]


async def test_disabled_provider_acknowledges_without_embedding(
    kenv: KnowledgeEnv, make_actor: Any
) -> None:
    t = await new_tenant(kenv, make_actor)
    page = t.pages["Design"]
    from devasya_api.workers.events import default_handlers

    handlers = default_handlers(embedder=None, settings=kenv.settings)
    event = (await _pending_event_ids(kenv, t))[0]
    assert await kenv.process(event, handlers) == "processed"
    assert await kenv.embeddings(page) == []
    assert (await kenv.status(page))["status"] == "pending"  # never claims 'indexed'


async def test_failure_retries_then_dead_letters_and_marks_failed(
    kenv: KnowledgeEnv, make_actor: Any
) -> None:
    t = await new_tenant(kenv, make_actor)
    page = t.pages["Design"]
    event = (await _pending_event_ids(kenv, t))[0]
    handlers = kenv.handlers(counting(CountingHash(fail_on_call=1)))
    relay = kenv.relay(t)
    outcomes: list[str] = []
    for attempt in range(1, 4):
        assert await relay.poll_once() >= 1
        outcomes.append(await kenv.process(event, handlers))
        status = await kenv.status(page)
        assert status["status"] != "indexed"
        assert status["attempts"] == attempt
        assert status["last_error"] == "RuntimeError"  # class only, never the message
        if attempt < 3:
            assert status["status"] == "pending"
            assert status["failed_stage"] is None
            await kenv.make_due(event)
    assert outcomes == ["retry_scheduled", "retry_scheduled", "dead_lettered"]
    status = await kenv.status(page)
    assert (status["status"], status["failed_stage"]) == ("failed", "embedding")
    state = await kenv.event_state(event)
    assert state["dead"]
    assert "SECRET-DOC-TEXT" not in (state["last_error"] or "")
    assert await kenv.embeddings(page) == []


async def test_failure_midway_rolls_back_every_embedding_of_the_page(
    kenv: KnowledgeEnv, make_actor: Any
) -> None:
    t = await new_tenant(kenv, make_actor)
    page = t.pages["Design"]
    event = (await _pending_event_ids(kenv, t))[0]
    # Batch size 4 and five blocks: the first batch succeeds, the second fails.
    handlers = kenv.handlers(counting(CountingHash(fail_on_call=2)))
    await kenv.relay(t).poll_once()
    assert await kenv.process(event, handlers) == "retry_scheduled"
    assert await kenv.embeddings(page) == []
    assert (await kenv.status(page))["status"] == "pending"
    # The retry with a healthy embedder completes the page.
    await kenv.make_due(event)
    await kenv.relay(t).poll_once()
    assert await kenv.process(event) == "processed"
    assert len(await kenv.embeddings(page)) == 5
    assert (await kenv.status(page))["status"] == "indexed"


async def test_dimension_mismatch_fails_safely(kenv: KnowledgeEnv, make_actor: Any) -> None:
    t = await new_tenant(kenv, make_actor)
    page = t.pages["Design"]

    class Wrong(HashEmbedder):
        def __init__(self) -> None:
            super().__init__(dimensions=3)

    bad = AsyncEmbedder(Wrong(), EmbedderInfo("hash-test-double@v1", "hash-test-double", "v1", 384))
    event = (await _pending_event_ids(kenv, t))[0]
    await kenv.relay(t).poll_once()
    assert await kenv.process(event, kenv.handlers(bad)) == "retry_scheduled"
    assert await kenv.embeddings(page) == []
    status = await kenv.status(page)
    assert status["status"] == "pending"
    assert status["last_error"] == "EmbeddingDimensionError"


async def test_duplicate_delivery_and_restart_after_crash(
    kenv: KnowledgeEnv, make_actor: Any
) -> None:
    t = await new_tenant(kenv, make_actor)
    page = t.pages["Design"]
    event = (await _pending_event_ids(kenv, t))[0]
    assert await kenv.relay(t).poll_once() >= 1
    # A restarted relay cannot take a live claim, but reclaims it once the lease expired.
    assert await kenv.relay(t).poll_once() == 0
    async with kenv.worker_sessions() as s, s.begin():
        await s.execute(
            text("UPDATE outbox_events SET claimed_at = now() - interval '1 hour' WHERE id = :i"),
            {"i": event},
        )
    assert await kenv.relay(t).poll_once() == 1
    assert (await kenv.event_state(event))["attempts"] == 2
    # Both (duplicate) jobs run: exactly one indexes, the other acknowledges.
    results = await asyncio.gather(kenv.process(event), kenv.process(event))
    assert sorted(results) == ["already_finished", "processed"]
    assert len(await kenv.embeddings(page)) == 5


async def test_two_events_for_one_page_run_concurrently_without_duplicates(
    kenv: KnowledgeEnv, make_actor: Any
) -> None:
    t = await new_tenant(kenv, make_actor)
    page = t.pages["Design"]
    first = (await _pending_event_ids(kenv, t))[0]
    second = await _request_rebuild(kenv, t, page)
    results = await asyncio.gather(kenv.process(first), kenv.process(second))
    assert list(results) == ["processed", "processed"]
    assert len(await kenv.embeddings(page)) == 5
    assert (await kenv.status(page))["status"] == "indexed"


async def test_events_never_cross_workspaces(kenv: KnowledgeEnv, make_actor: Any, api: Api) -> None:
    a = await new_tenant(kenv, make_actor)
    b = await kenv.tenant(make_actor("Other"), {"Secret": [BlockSpec("x", "other tenant text")]})
    # An event whose aggregate belongs to B but whose workspace_id is A must not index B.
    forged = await _forge_event(kenv, a, b.pages["Secret"])
    await kenv.process(forged)
    assert await kenv.embeddings(b.pages["Secret"]) == []
    assert (await kenv.status(b.pages["Secret"]))["status"] == "pending"


async def _forge_event(kenv: KnowledgeEnv, claimed: Tenant, foreign_page: UUID) -> UUID:
    import json
    import uuid

    event_id = uuid.uuid4()
    async with kenv.collab.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO outbox_events (id, workspace_id, actor_user_id, aggregate_type, "
                "aggregate_id, event_type, payload) VALUES (:id, :w, NULL, 'page', :p, "
                "'page.projection.updated', CAST(:payload AS jsonb))"
            ),
            {
                "id": event_id,
                "w": claimed.workspace_id,
                "p": foreign_page,
                "payload": json.dumps(
                    {"v": 1, "page_id": str(foreign_page), "revision": 1, "block_count": 1}
                ),
            },
        )
    return event_id


async def test_inference_holds_no_status_lock_and_newer_projection_wins(
    kenv: KnowledgeEnv, make_actor: Any
) -> None:
    t = await new_tenant(kenv, make_actor, {"Design": []})
    page = t.pages["Design"]
    first = await kenv.project(t, "Design", [BlockSpec("a", "first version text")], revision=1)
    second_event: list[UUID | None] = []

    class Interleaving(AsyncEmbedder):
        async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
            # Collab stores a new projection while this page is being embedded. If the
            # indexer held the status row lock, this would block forever.
            second_event.append(
                await asyncio.wait_for(
                    kenv.project(t, "Design", [BlockSpec("a", "second version text")], revision=2),
                    10,
                )
            )
            return await super().embed_documents(texts)

    embedder = Interleaving(
        CountingHash(), EmbedderInfo("hash-test-double@v1", "hash-test-double", "v1", 384)
    )
    assert await kenv.process(first, kenv.handlers(embedder)) == "processed"
    # Superseded: nothing written, status still pending at the newer revision.
    assert await kenv.embeddings(page) == []
    status = await kenv.status(page)
    assert (status["status"], status["projected_revision"]) == ("pending", 2)
    # The newer event indexes the latest projection.
    assert await kenv.process(second_event[0]) == "processed"
    rows = await kenv.embeddings(page)
    assert [r["source_revision"] for r in rows] == [2]
    assert (await kenv.status(page))["indexed_revision"] == 2
