"""Seed pages and blocks through the restricted roles, then index with the real worker code.

* user, workspace and pages: ``devasya_app`` with the RLS context (the API services),
* blocks and ``page_index_status``: ``devasya_collab``, exactly like the projection
  (contract section 4 row mapping),
* embeddings: ``devasya_api.workers.indexing.index_page`` as ``devasya_worker``.

Seeding is idempotent: pages are matched by title, existing blocks are left alone.
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from uuid import UUID

from devasya_ml.evaluation.dataset import EvalPage
from sqlalchemy import text

from devasya_api.auth.protocols import Principal
from devasya_api.core.config import Settings
from devasya_api.db.rls import set_request_context
from devasya_api.domain.schemas import PageCreate
from devasya_api.evaluation.infra import Engines
from devasya_api.knowledge.providers import AsyncEmbedder
from devasya_api.services import pages as page_service
from devasya_api.services import workspaces
from devasya_api.workers.indexing import index_page

BLOCK_NAMESPACE = uuid.UUID("3d6f0a52-8c1e-4b7a-9f2d-6a1b0c9e7d44")
USER_NAMESPACE = uuid.UUID("5a1e0a3c-0000-4e5a-9a6b-7e57e57e57e5")
SEED_REVISION = 1

_INSERT_BLOCK = text(
    "INSERT INTO blocks (id, workspace_id, page_id, source_block_id, block_type, "
    "parent_block_id, position, ordinal, depth, text, heading_path, heading_context, "
    "content_hash, source_revision) VALUES (:id, :w, :p, :sid, :bt, :parent, :pos, :ord, "
    ":depth, :text, :hp, :hc, :hash, :rev)"
)
_INSERT_STATUS = text(
    "INSERT INTO page_index_status (page_id, workspace_id, status, projected_revision, "
    "block_count) VALUES (:p, :w, 'pending', :rev, :n)"
)
_UPDATE_STATUS = text(
    "UPDATE page_index_status SET status = 'pending', projected_revision = :rev, "
    "block_count = :n, failed_stage = NULL, last_error = NULL WHERE page_id = :p"
)


def block_uuid(page_id: UUID, source_block_id: str) -> UUID:
    return uuid.uuid5(BLOCK_NAMESPACE, f"{page_id}:{source_block_id}")


def eval_user_id(label: str) -> UUID:
    return uuid.uuid5(USER_NAMESPACE, label)


@dataclass
class SeededWorkspace:
    user_id: UUID
    workspace_id: UUID
    page_ids: dict[str, UUID] = field(default_factory=dict)  # page key -> id
    seed_seconds: float = 0.0
    blocks: int = 0


@dataclass
class IndexStats:
    seconds: float = 0.0
    embed_seconds: float = 0.0
    embedded: int = 0
    skipped: int = 0

    @property
    def embedding_blocks_per_second(self) -> float:
        return self.embedded / self.embed_seconds if self.embed_seconds > 0 else 0.0


async def _ensure_pages(
    engines: Engines, principal: Principal, workspace_id: UUID, pages: Sequence[EvalPage]
) -> dict[str, UUID]:
    sessions = engines.app_sessions()
    async with sessions() as session, session.begin():
        await set_request_context(session, principal.user_id)
        rows = await session.execute(
            text("SELECT title, id FROM pages WHERE workspace_id = :w"), {"w": workspace_id}
        )
        existing: dict[str, UUID] = {title: pid for title, pid in rows}
    ids: dict[str, UUID] = {}
    for item in pages:
        if item.title in existing:
            ids[item.key] = existing[item.title]
            continue
        async with sessions() as session, session.begin():
            await set_request_context(session, principal.user_id)
            created = await page_service.create_page(
                session, principal, workspace_id, PageCreate(title=item.title)
            )
        ids[item.key] = created.id
    return ids


def _block_rows(workspace_id: UUID, page_id: UUID, item: EvalPage) -> list[dict[str, object]]:
    ids = {b.key: block_uuid(page_id, b.key) for b in item.blocks}
    siblings: dict[str | None, int] = {}
    rows: list[dict[str, object]] = []
    for ordinal, block in enumerate(item.blocks):
        position = siblings.get(block.parent_key, 0)
        siblings[block.parent_key] = position + 1
        context = " / ".join(block.heading_path)
        digest = hashlib.sha256(
            json.dumps(
                [block.block_type, block.text, context, {}, block.parent_key, position]
            ).encode()
        ).digest()
        rows.append(
            {
                "id": ids[block.key],
                "w": workspace_id,
                "p": page_id,
                "sid": block.key,
                "bt": block.block_type,
                "parent": ids[block.parent_key] if block.parent_key else None,
                "pos": position,
                "ord": ordinal,
                "depth": block.depth,
                "text": block.text,
                "hp": list(block.heading_path),
                "hc": context,
                "hash": digest,
                "rev": SEED_REVISION,
            }
        )
    return rows


async def seed_pages(engines: Engines, pages: Sequence[EvalPage], *, label: str) -> SeededWorkspace:
    """Create the user, workspace, pages and projected blocks. ``label`` fixes the user id."""
    started = time.perf_counter()
    user_id = eval_user_id(label)
    principal = Principal(user_id=user_id, display_name="Evaluation user")
    sessions = engines.app_sessions()
    async with sessions() as session, session.begin():
        await set_request_context(session, user_id)
        me = await workspaces.bootstrap(session, principal)
    workspace_id = UUID(str(me.default_workspace_id))
    seeded = SeededWorkspace(user_id, workspace_id)
    seeded.page_ids = await _ensure_pages(engines, principal, workspace_id, pages)
    async with engines.collab.begin() as conn:
        for item in pages:
            page_id = seeded.page_ids[item.key]
            rows = _block_rows(workspace_id, page_id, item)
            present = {
                r[0]
                for r in await conn.execute(
                    text("SELECT id FROM blocks WHERE page_id = :p"), {"p": page_id}
                )
            }
            new_rows = [r for r in rows if r["id"] not in present]
            if new_rows:  # the dataset is content-addressed, so existing rows are current
                await conn.execute(_INSERT_BLOCK, new_rows)
            params = {"p": page_id, "w": workspace_id, "rev": SEED_REVISION, "n": len(rows)}
            updated = await conn.execute(_UPDATE_STATUS, params)
            if updated.rowcount == 0:
                await conn.execute(_INSERT_STATUS, params)
            seeded.blocks += len(rows)
    seeded.seed_seconds = time.perf_counter() - started
    return seeded


async def index_workspace(
    engines: Engines, embedder: AsyncEmbedder, settings: Settings, seeded: SeededWorkspace
) -> IndexStats:
    """Embed every page with ``embedder`` through the real indexing code path."""
    stats = IndexStats()
    started = time.perf_counter()
    sessions = engines.worker_sessions()
    for page_id in seeded.page_ids.values():
        async with sessions() as session, session.begin():
            outcome = await index_page(
                session, embedder, settings, workspace_id=seeded.workspace_id, page_id=page_id
            )
        stats.embedded += outcome.embedded
        stats.skipped += outcome.skipped
        stats.embed_seconds += outcome.embed_ms / 1000
    stats.seconds = time.perf_counter() - started
    return stats


async def count_rows(engines: Engines, workspace_id: UUID, model_key: str) -> tuple[int, int]:
    """(blocks, embeddings for ``model_key``) of a workspace, read as the worker."""
    async with engines.worker.connect() as conn:
        blocks = (
            await conn.execute(
                text("SELECT count(*) FROM blocks WHERE workspace_id = :w"), {"w": workspace_id}
            )
        ).scalar_one()
        embeddings = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM block_embeddings "
                    "WHERE workspace_id = :w AND model_key = :k"
                ),
                {"w": workspace_id, "k": model_key},
            )
        ).scalar_one()
    return int(blocks), int(embeddings)
