"""Indexing handler: embeds the projected blocks of a page (contract section 5).

Runs inside the outbox job's transaction as ``devasya_worker``. Reads and inference happen
without locking ``page_index_status`` (collab upserts that row on every document save).
Only the short write phase locks it ``FOR UPDATE`` and re-checks ``projected_revision``;
if a newer projection landed, nothing is written and the newer event re-indexes.

* The ``blocks`` table only ever holds the latest projection, so every event indexes the
  latest state. A stale event (older revision than ``projected_revision``) therefore never
  overwrites newer embeddings: it embeds the current blocks, and the later event finds
  nothing left to do.
* Unchanged input (same sha256) is not embedded again; only ``source_revision`` moves.
* Upserts carry ``WHERE block_embeddings.source_revision <= EXCLUDED.source_revision``.
* Logs and span attributes carry counts and timings only, never block text.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from opentelemetry import trace
from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from devasya_api.core.config import Settings
from devasya_api.db.models import BlockEmbedding
from devasya_api.knowledge.providers import AsyncEmbedder
from devasya_api.knowledge.text import build_embedding_input, content_hash
from devasya_api.workers import graph_jobs
from devasya_api.workers.events import (
    Handler,
    HandlerContext,
    OutboxEvent,
    PageArchived,
    PageIndexRequested,
    PageMoved,
    PageProjectionUpdated,
    PageUpdated,
    log_event,
)

logger = logging.getLogger("devasya_api.workers.indexing")
_tracer = trace.get_tracer("devasya_api.workers.indexing")

INDEXING_EVENT_TYPES = frozenset(
    {"page.projection.updated", "page.index.requested", "page.updated"}
)
MAX_STATUS_ERROR_LENGTH = 500

_UUID_ARRAY = ARRAY(PG_UUID(as_uuid=True))

_PAGE = text(
    "SELECT title, archived_at IS NOT NULL AS archived FROM pages "
    "WHERE id = :page_id AND workspace_id = :workspace_id"
)
_LOCK_STATUS = text(
    """
    SELECT status, projected_revision, indexed_revision, embedding_model
    FROM page_index_status
    WHERE page_id = :page_id AND workspace_id = :workspace_id
    FOR UPDATE
    """
)
_READ_STATUS = text(
    """
    SELECT status, projected_revision, indexed_revision, embedding_model
    FROM page_index_status
    WHERE page_id = :page_id AND workspace_id = :workspace_id
    """
)
_BLOCKS = text(
    """
    SELECT id, heading_context, text, source_revision FROM blocks
    WHERE page_id = :page_id AND workspace_id = :workspace_id
    ORDER BY ordinal, id
    """
)
_EXISTING = text(
    """
    SELECT block_id, content_hash, source_revision FROM block_embeddings
    WHERE page_id = :page_id AND workspace_id = :workspace_id AND model_key = :model_key
    """
)
_BUMP_REVISION = text(
    """
    UPDATE block_embeddings SET source_revision = :source_revision
    WHERE block_id = :block_id AND model_key = :model_key AND workspace_id = :workspace_id
      AND source_revision <= :source_revision
    """
)
_DELETE_STALE = text(
    """
    DELETE FROM block_embeddings
    WHERE page_id = :page_id AND workspace_id = :workspace_id AND model_key = :model_key
      AND NOT (block_id = ANY(:keep))
    """
).bindparams(bindparam("keep", type_=_UUID_ARRAY))
_MARK_INDEXED = text(
    """
    UPDATE page_index_status
    SET status = 'indexed', indexed_revision = :revision, embedding_model = :model_key,
        embedded_count = :embedded_count, indexed_at = now(), attempts = 0,
        failed_stage = NULL, last_error = NULL, last_error_at = NULL
    WHERE page_id = :page_id AND workspace_id = :workspace_id
    """
)
_QUEUE_AGE = text("SELECT extract(epoch FROM now() - created_at) FROM outbox_events WHERE id = :id")
_RECORD_FAILURE = text(
    """
    UPDATE page_index_status
    SET attempts = :attempts, last_error = :error, last_error_at = now(),
        status = CASE WHEN :dead THEN 'failed' ELSE status END,
        failed_stage = CASE WHEN :dead THEN 'embedding' ELSE failed_stage END
    WHERE page_id = :page_id AND workspace_id = :workspace_id
    """
)


class IndexingError(Exception):
    """Wraps any indexing failure so only the original exception *class* is recorded.

    Provider or driver exceptions can echo input (document text); the outbox row and the
    status row must never contain it.
    """


@dataclass(frozen=True, slots=True)
class IndexOutcome:
    """Counts only. ``name`` is a short label (never page data)."""

    name: str
    blocks: int = 0
    embedded: int = 0
    skipped: int = 0
    deleted: int = 0
    embed_ms: float = 0.0


async def index_page(
    session: AsyncSession,
    embedder: AsyncEmbedder,
    settings: Settings,
    *,
    workspace_id: UUID,
    page_id: UUID,
    event_revision: int | None = None,
    skip_if_current: bool = False,
) -> IndexOutcome:
    """Bring the page's embeddings in line with its projected blocks (one transaction)."""
    key = {"page_id": page_id, "workspace_id": workspace_id}
    page = (await session.execute(_PAGE, key)).first()
    if page is None:
        return IndexOutcome("page_missing")
    # Phase 1: read without row locks (status first, so a projection committed meanwhile is
    # detected at the lock). Phase 2 (inference) holds no lock on page_index_status either,
    # so live document saves, which upsert that row, are never blocked by embedding work.
    status = (await session.execute(_READ_STATUS, key)).first()
    if status is None:
        # Never projected (collab writes the status row with the projection).
        return IndexOutcome("not_projected")
    if page.archived:
        return IndexOutcome("archived_skipped")

    model_key = embedder.model_key
    if (
        skip_if_current
        and status.status == "indexed"
        and status.indexed_revision is not None
        and status.indexed_revision >= status.projected_revision
        and status.embedding_model == model_key
        and (event_revision is None or event_revision <= status.indexed_revision)
    ):
        return IndexOutcome("already_current")
    stale_event = event_revision is not None and event_revision < status.projected_revision

    blocks = (await session.execute(_BLOCKS, key)).all()
    wanted: dict[UUID, tuple[str, bytes, int]] = {}  # block id -> (input, hash, revision)
    for block in blocks:
        embedding_input = build_embedding_input(page.title, block.heading_context, block.text)
        if embedding_input is not None:
            wanted[block.id] = (
                embedding_input,
                content_hash(embedding_input),
                block.source_revision,
            )

    existing = {
        row.block_id: (bytes(row.content_hash), row.source_revision)
        for row in (await session.execute(_EXISTING, {**key, "model_key": model_key}))
    }
    to_embed: list[UUID] = []
    to_bump: list[dict[str, object]] = []
    for block_id, (_, digest, revision) in wanted.items():
        current = existing.get(block_id)
        if current is None or current[0] != digest:
            to_embed.append(block_id)
        elif current[1] != revision:
            to_bump.append(
                {
                    "block_id": block_id,
                    "model_key": model_key,
                    "workspace_id": workspace_id,
                    "source_revision": revision,
                }
            )

    embed_ms = 0.0
    computed: list[tuple[list[UUID], list[list[float]]]] = []
    batch_size = settings.embedding_batch_size
    for start in range(0, len(to_embed), batch_size):
        chunk = to_embed[start : start + batch_size]
        started = time.perf_counter()
        vectors = await embedder.embed_documents([wanted[b][0] for b in chunk])
        embed_ms += (time.perf_counter() - started) * 1000
        computed.append((chunk, vectors))
    # Phase 3: short write phase under the status row lock. If a newer projection landed
    # since phase 1, write nothing: its own event (written with the projection) re-indexes.
    locked = (await session.execute(_LOCK_STATUS, key)).first()
    if locked is None or locked.projected_revision != status.projected_revision:
        return IndexOutcome("superseded", blocks=len(blocks), embed_ms=embed_ms)
    for block_ids, vectors in computed:
        await _upsert(session, embedder, workspace_id, page_id, block_ids, vectors, wanted)
    if to_bump:
        await session.execute(_BUMP_REVISION, to_bump)
    deleted = await session.execute(
        _DELETE_STALE, {**key, "model_key": model_key, "keep": list(wanted)}
    )
    await session.execute(
        _MARK_INDEXED,
        {
            **key,
            "revision": status.projected_revision,
            "model_key": model_key,
            "embedded_count": len(wanted),
        },
    )
    return IndexOutcome(
        "indexed_latest_after_stale_event" if stale_event else "indexed",
        blocks=len(blocks),
        embedded=len(to_embed),
        skipped=len(wanted) - len(to_embed),
        deleted=int(deleted.rowcount),  # type: ignore[attr-defined]
        embed_ms=embed_ms,
    )


async def _upsert(
    session: AsyncSession,
    embedder: AsyncEmbedder,
    workspace_id: UUID,
    page_id: UUID,
    block_ids: Sequence[UUID],
    vectors: Sequence[Sequence[float]],
    wanted: dict[UUID, tuple[str, bytes, int]],
) -> None:
    info = embedder.info
    rows = [
        {
            "block_id": block_id,
            "model_key": info.model_key,
            "workspace_id": workspace_id,
            "page_id": page_id,
            "model_name": info.model_name,
            "model_revision": info.model_revision,
            "dimensions": info.dimensions,
            "embedding": list(vector),
            "content_hash": wanted[block_id][1],
            "source_revision": wanted[block_id][2],
        }
        for block_id, vector in zip(block_ids, vectors, strict=True)
    ]
    insert = pg_insert(BlockEmbedding).values(rows)
    excluded = insert.excluded
    await session.execute(
        insert.on_conflict_do_update(
            index_elements=[BlockEmbedding.block_id, BlockEmbedding.model_key],
            set_={
                "model_name": excluded.model_name,
                "model_revision": excluded.model_revision,
                "dimensions": excluded.dimensions,
                "embedding": excluded.embedding,
                "content_hash": excluded.content_hash,
                "source_revision": excluded.source_revision,
            },
            where=BlockEmbedding.source_revision <= excluded.source_revision,
        )
    )


async def _handle(
    ctx: HandlerContext,
    embedder: AsyncEmbedder | None,
    settings: Settings,
    *,
    revision: int | None,
    skip_if_current: bool,
) -> None:
    event = ctx.event
    if embedder is None:
        # Provider disabled: the page stays 'pending'; `cli.index rebuild` re-queues it once
        # an embedder is configured. Lexical search does not depend on embeddings.
        logger.warning(
            "indexing skipped: embedding provider disabled",
            extra={"event_id": str(event.id), "event_type": event.event_type},
        )
        return
    started = time.perf_counter()
    queue_age = (await ctx.session.execute(_QUEUE_AGE, {"id": event.id})).scalar_one_or_none()
    with _tracer.start_as_current_span("indexing.page") as span:
        try:
            outcome = await index_page(
                ctx.session,
                embedder,
                settings,
                workspace_id=event.workspace_id,
                page_id=event.aggregate_id,
                event_revision=revision,
                skip_if_current=skip_if_current,
            )
        except Exception as exc:  # noqa: BLE001 - wrapped, class name only
            logger.warning(
                "indexing failed",
                extra={
                    "event_id": str(event.id),
                    "page_id": str(event.aggregate_id),
                    "error_class": type(exc).__name__,
                },
            )
            raise IndexingError(type(exc).__name__) from None
        total_ms = (time.perf_counter() - started) * 1000
        attributes: dict[str, str | int | float] = {
            "indexing.outcome": outcome.name,
            "indexing.blocks": outcome.blocks,
            "indexing.embedded": outcome.embedded,
            "indexing.skipped": outcome.skipped,
            "indexing.deleted": outcome.deleted,
            "indexing.embed_ms": round(outcome.embed_ms, 2),
            "indexing.total_ms": round(total_ms, 2),
        }
        if queue_age is not None:
            attributes["indexing.queue_age_s"] = round(float(queue_age), 3)
        span.set_attributes(attributes)
    logger.info(
        "page indexed",
        extra={
            "event_id": str(event.id),
            "workspace_id": str(event.workspace_id),
            "page_id": str(event.aggregate_id),
            **{k.removeprefix("indexing."): v for k, v in attributes.items()},
        },
    )


def make_indexing_handlers(
    embedder: AsyncEmbedder | None, settings: Settings
) -> dict[str, Handler]:
    """Handlers for the event types that (re)index a page and update its knowledge graph."""

    async def graph(ctx: HandlerContext, *, force: bool) -> None:
        # Knowledge graph (M7): after embedding, in a savepoint; never fails the event.
        await graph_jobs.update_page_safely(
            ctx.session,
            settings,
            embedder,
            workspace_id=ctx.event.workspace_id,
            page_id=ctx.event.aggregate_id,
            force=force,
        )

    async def projection_updated(ctx: HandlerContext) -> None:
        assert isinstance(ctx.payload, PageProjectionUpdated)  # noqa: S101 - type narrowing
        await _handle(ctx, embedder, settings, revision=ctx.payload.revision, skip_if_current=True)
        await graph(ctx, force=False)

    async def index_requested(ctx: HandlerContext) -> None:
        assert isinstance(ctx.payload, PageIndexRequested)  # noqa: S101
        await _handle(ctx, embedder, settings, revision=None, skip_if_current=False)
        await graph(ctx, force=True)

    async def page_updated(ctx: HandlerContext) -> None:
        assert isinstance(ctx.payload, PageUpdated)  # noqa: S101
        if "title" not in ctx.payload.fields:
            await log_event(ctx)
            return
        await _handle(ctx, embedder, settings, revision=None, skip_if_current=False)
        await graph(ctx, force=True)

    async def page_moved(ctx: HandlerContext) -> None:
        assert isinstance(ctx.payload, PageMoved)  # noqa: S101
        await log_event(ctx)
        await graph(ctx, force=True)

    async def page_archived(ctx: HandlerContext) -> None:
        assert isinstance(ctx.payload, PageArchived)  # noqa: S101
        await log_event(ctx)
        await graph_jobs.remove_pages_safely(
            ctx.session,
            settings,
            ctx.event.workspace_id,
            [ctx.payload.page_id, *ctx.payload.archived_page_ids],
        )

    return {
        "page.projection.updated": projection_updated,
        "page.index.requested": index_requested,
        "page.updated": page_updated,
        "page.moved": page_moved,
        "page.archived": page_archived,
    }


def is_indexing_event(event: OutboxEvent) -> bool:
    """Whether a failure of ``event`` should be reflected in ``page_index_status``."""
    if event.event_type not in INDEXING_EVENT_TYPES:
        return False
    if event.event_type == "page.updated":
        fields = event.payload.get("fields") if isinstance(event.payload, dict) else None
        return isinstance(fields, list) and "title" in fields
    return True


async def record_indexing_failure(
    session: AsyncSession, event: OutboxEvent, *, error: str, attempts: int, dead_lettered: bool
) -> None:
    """Failure hook (second transaction). Stores the error class only; ``failed`` once the
    event is dead-lettered. Never sets ``indexed``."""
    head, _, detail = error.partition(":")
    # IndexingError carries the original exception class as its message.
    error_class = (detail if head.strip() == "IndexingError" else head).strip()
    error_class = error_class[:MAX_STATUS_ERROR_LENGTH]
    await session.execute(
        _RECORD_FAILURE,
        {
            "page_id": event.aggregate_id,
            "workspace_id": event.workspace_id,
            "attempts": attempts,
            "error": error_class,
            "dead": dead_lettered,
        },
    )
