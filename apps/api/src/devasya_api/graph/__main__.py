"""Knowledge-graph operations, run as the restricted ``devasya_worker`` role.

    uv run python -m devasya_api.graph rebuild --workspace <uuid> [--no-embeddings]
    uv run python -m devasya_api.graph export --workspace <uuid> --out <file.json>
    uv run python -m devasya_api.graph merge [--workspace <uuid>]

``rebuild`` re-extracts every active page of the workspace (two passes, so entities found
on later pages are linked on earlier ones), removes the evidence of archived pages and runs
approved merges. ``export`` writes the graph-ML export (contract section 3). Output is JSON
with ids and counts only (no page text, no entity names on stdout).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from devasya_api.core.config import Settings, get_settings
from devasya_api.graph.store import (
    GraphDeps,
    export_graph,
    remove_pages,
    run_merges,
    update_page_graph,
)
from devasya_api.knowledge.providers import AsyncEmbedder, build_embedder

REBUILD_PASSES = 2


async def rebuild_workspace(
    factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    workspace_id: UUID,
    *,
    embedder: AsyncEmbedder | None = None,
    passes: int = REBUILD_PASSES,
    deps: GraphDeps | None = None,
) -> dict[str, Any]:
    deps = deps or GraphDeps(embedder=embedder)
    async with factory() as session:
        rows = await session.execute(
            text(
                "SELECT id, archived_at IS NOT NULL AS archived FROM pages WHERE workspace_id = :w "
                "ORDER BY id"
            ),
            {"w": workspace_id},
        )
        pages = [(r.id, bool(r.archived)) for r in rows]
    active = [pid for pid, archived in pages if not archived]
    archived = [pid for pid, flag in pages if flag]
    counts: dict[str, Any] = {"workspace_id": str(workspace_id), "pages": len(active)}
    failed = 0
    for _ in range(passes):
        for page_id in active:
            try:
                async with factory() as session, session.begin():
                    await update_page_graph(
                        session,
                        settings,
                        workspace_id=workspace_id,
                        page_id=page_id,
                        force=True,
                        deps=deps,
                    )
            except Exception:  # noqa: BLE001 - reported as a count
                failed += 1
    if archived:
        async with factory() as session, session.begin():
            await remove_pages(session, workspace_id, archived)
    async with factory() as session, session.begin():
        counts["merged"] = await run_merges(session, workspace_id)
    async with factory() as session:
        stats = (
            await session.execute(
                text(
                    "SELECT (SELECT count(*) FROM kg_nodes WHERE workspace_id = :w "
                    "AND status = 'active') AS nodes, (SELECT count(*) FROM kg_edges "
                    "WHERE workspace_id = :w AND status IN ('inferred', 'confirmed')) AS edges"
                ),
                {"w": workspace_id},
            )
        ).one()
    counts.update(
        archived_pages=len(archived),
        failed_page_updates=failed,
        nodes=int(stats.nodes),
        edges=int(stats.edges),
    )
    return counts


async def _main(args: argparse.Namespace) -> int:
    settings = get_settings()
    engine = create_async_engine(
        settings.worker_database_url.get_secret_value(), hide_parameters=True
    )
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        if args.command == "rebuild":
            embedder = None if args.no_embeddings else build_embedder(settings)
            result = await rebuild_workspace(factory, settings, args.workspace, embedder=embedder)
            print(json.dumps(result))
            return 1 if result["failed_page_updates"] else 0
        if args.command == "export":
            async with factory() as session:
                data = await export_graph(session, args.workspace)
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(json.dumps(data, indent=1) + "\n")
            print(
                json.dumps(
                    {
                        "out": str(args.out),
                        **{k: data["meta"][k] for k in ("node_count", "edge_count")},
                    }
                )
            )
            return 0
        async with factory() as session, session.begin():
            merged = await run_merges(session, args.workspace)
        print(json.dumps({"merged": merged}))
        return 0
    finally:
        await engine.dispose()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m devasya_api.graph", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    rebuild = sub.add_parser("rebuild")
    rebuild.add_argument("--workspace", type=UUID, required=True)
    rebuild.add_argument("--no-embeddings", action="store_true")
    export = sub.add_parser("export")
    export.add_argument("--workspace", type=UUID, required=True)
    export.add_argument("--out", type=Path, required=True)
    merge = sub.add_parser("merge")
    merge.add_argument("--workspace", type=UUID, default=None)
    args = parser.parse_args(argv)
    sys.exit(asyncio.run(_main(args)))


if __name__ == "__main__":
    main()
