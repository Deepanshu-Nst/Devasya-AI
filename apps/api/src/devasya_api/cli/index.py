"""Indexing operations, run as the restricted ``devasya_worker`` role.

    uv run python -m devasya_api.cli.index rebuild --workspace <uuid> [--page <uuid>]
    uv run python -m devasya_api.cli.index health [--workspace <uuid>]
    uv run python -m devasya_api.cli.index dead-letters [--limit N]

``rebuild`` always needs an explicit workspace (never "all"). It queues
``page.index.requested`` events; the worker re-embeds (unchanged content is skipped by
hash). Output is JSON with ids, counts, statuses and error classes only: no document text.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import uuid
from collections.abc import Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from devasya_api.core.config import Settings, get_settings

MAX_REBUILD_PAGES = 100_000
_INDEXING_EVENTS = ("page.projection.updated", "page.index.requested", "page.updated")

_PAGES = text(
    """
    SELECT id FROM pages
    WHERE workspace_id = :workspace_id AND archived_at IS NULL
      AND (CAST(:page_id AS uuid) IS NULL OR id = CAST(:page_id AS uuid))
    ORDER BY id LIMIT :limit
    """
)
_INSERT_EVENT = text(
    """
    INSERT INTO outbox_events
        (id, workspace_id, actor_user_id, aggregate_type, aggregate_id, event_type, payload)
    VALUES (:id, :workspace_id, NULL, 'page', :page_id, 'page.index.requested',
            CAST(:payload AS jsonb))
    """
)
_STATUS_COUNTS = text(
    """
    SELECT status, count(*) AS pages FROM page_index_status
    WHERE CAST(:workspace_id AS uuid) IS NULL OR workspace_id = CAST(:workspace_id AS uuid)
    GROUP BY status ORDER BY status
    """
)
_OLDEST_PENDING = text(
    """
    SELECT extract(epoch FROM now() - min(updated_at)) FROM page_index_status
    WHERE status = 'pending'
      AND (CAST(:workspace_id AS uuid) IS NULL OR workspace_id = CAST(:workspace_id AS uuid))
    """
)
_DEAD_COUNT = text(
    """
    SELECT count(*) FROM outbox_events
    WHERE dead_lettered_at IS NOT NULL AND event_type = ANY(:types)
      AND (CAST(:workspace_id AS uuid) IS NULL OR workspace_id = CAST(:workspace_id AS uuid))
    """
)
_DEAD_LETTERS = text(
    """
    SELECT id, workspace_id, event_type, attempts, dead_lettered_at, last_error
    FROM outbox_events
    WHERE dead_lettered_at IS NOT NULL AND event_type = ANY(:types)
    ORDER BY dead_lettered_at DESC, id LIMIT :limit
    """
)


def _error_class(last_error: str | None) -> str | None:
    """``"RuntimeError: message"`` -> ``"RuntimeError"``. Messages are never printed."""
    return last_error.split(":", 1)[0].strip()[:100] if last_error else None


async def rebuild(engine: AsyncEngine, workspace_id: UUID, page_id: UUID | None) -> dict[str, Any]:
    async with engine.begin() as conn:
        pages = [
            row[0]
            for row in await conn.execute(
                _PAGES,
                {
                    "workspace_id": workspace_id,
                    "page_id": page_id,
                    "limit": MAX_REBUILD_PAGES,
                },
            )
        ]
        if page_id is not None and not pages:
            raise LookupError("page not found in this workspace (or archived)")
        events = [
            {
                "id": uuid.uuid4(),
                "workspace_id": workspace_id,
                "page_id": page,
                "payload": json.dumps({"v": 1, "page_id": str(page), "reason": "rebuild"}),
            }
            for page in pages
        ]
        if events:
            await conn.execute(_INSERT_EVENT, events)
    return {"workspace_id": str(workspace_id), "requested_pages": len(pages)}


async def health(engine: AsyncEngine, workspace_id: UUID | None) -> dict[str, Any]:
    params = {"workspace_id": workspace_id}
    async with engine.connect() as conn:
        counts = {row.status: row.pages for row in await conn.execute(_STATUS_COUNTS, params)}
        oldest = (await conn.execute(_OLDEST_PENDING, params)).scalar_one_or_none()
        dead = (
            await conn.execute(_DEAD_COUNT, {**params, "types": list(_INDEXING_EVENTS)})
        ).scalar_one()
    return {
        "workspace_id": str(workspace_id) if workspace_id else None,
        "status_counts": counts,
        "oldest_pending_age_seconds": round(float(oldest), 1) if oldest is not None else None,
        "dead_letters": int(dead),
    }


async def dead_letters(engine: AsyncEngine, limit: int) -> dict[str, Any]:
    async with engine.connect() as conn:
        rows = (
            await conn.execute(_DEAD_LETTERS, {"types": list(_INDEXING_EVENTS), "limit": limit})
        ).all()
    return {
        "dead_letters": [
            {
                "event_id": str(row.id),
                "workspace_id": str(row.workspace_id),
                "event_type": row.event_type,
                "error_class": _error_class(row.last_error),
                "attempts": row.attempts,
                "dead_lettered_at": row.dead_lettered_at.isoformat(),
            }
            for row in rows
        ]
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="devasya_api.cli.index", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    rebuild_p = sub.add_parser("rebuild", help="queue re-indexing for a workspace or one page")
    rebuild_p.add_argument("--workspace", type=UUID, required=True)
    rebuild_p.add_argument("--page", type=UUID)
    health_p = sub.add_parser("health", help="indexing status counts (no text)")
    health_p.add_argument("--workspace", type=UUID)
    dead_p = sub.add_parser("dead-letters", help="dead-lettered indexing events (no text)")
    dead_p.add_argument("--limit", type=int, default=20)
    return parser


async def run(args: argparse.Namespace, settings: Settings) -> dict[str, Any]:
    engine = create_async_engine(settings.worker_database_url.get_secret_value())
    try:
        if args.command == "rebuild":
            return await rebuild(engine, args.workspace, args.page)
        if args.command == "health":
            return await health(engine, args.workspace)
        return await dead_letters(engine, max(1, min(args.limit, 200)))
    finally:
        await engine.dispose()


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        output = asyncio.run(run(args, get_settings()))
    except LookupError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(output, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
