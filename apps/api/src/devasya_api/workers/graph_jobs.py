"""Knowledge-graph work inside the indexing worker (contract section 3).

* After a page's projection changes (``page.projection.updated``) the page graph is updated
  incrementally (skipped when ``kg_page_state.extracted_version`` is current).
  ``page.index.requested`` (rebuild), a title change and a restore force a re-extraction.
* ``page.archived`` removes the evidence of the archived pages and retires what depended on
  it; ``page.moved`` re-extracts the page (its parent edge changes).
* ``run_graph_merges`` (ARQ cron) executes merge candidates that an editor approved.

Graph work runs in a SAVEPOINT of the outbox job's transaction: a graph failure is recorded
in ``kg_page_state`` (error class only) and never fails or blocks embedding.
"""

from __future__ import annotations

import importlib
import logging
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from devasya_api.core.config import Settings
from devasya_api.graph.store import (
    GraphDeps,
    GraphOutcome,
    mark_failed,
    remove_pages,
    run_merges,
    update_page_graph,
)
from devasya_api.knowledge.providers import AsyncEmbedder

logger = logging.getLogger("devasya_api.workers.graph")

_classifier_cache: dict[str, Any] = {}
_llm_cache: dict[str, Any] = {}


def graph_active(settings: Settings) -> bool:
    return settings.graph_enabled and settings.graph_extractor != "disabled"


def load_classifier(settings: Settings) -> Any | None:
    """``devasya_api.knowledge.classifier.build_classifier`` when the ML adapter exists and an
    artifact is configured; otherwise ``None`` (content type is then not stored)."""
    if "value" in _classifier_cache:
        return _classifier_cache["value"]
    value: Any | None = None
    try:
        module = importlib.import_module("devasya_api.knowledge.classifier")
        build = getattr(module, "build_classifier", None)
        value = build(settings) if build is not None else None
    except ImportError:
        value = None
    except Exception as exc:  # noqa: BLE001 - optional adapter
        logger.warning("content classifier unavailable", extra={"error_class": type(exc).__name__})
        value = None
    _classifier_cache["value"] = value
    return value


def load_llm(settings: Settings) -> Any | None:
    if settings.graph_extractor != "llm":
        return None
    if "value" not in _llm_cache:
        from devasya_api.llm.factory import build_llm_provider

        _llm_cache["value"] = build_llm_provider(settings)
    return _llm_cache["value"]


def graph_deps(settings: Settings, embedder: AsyncEmbedder | None) -> GraphDeps:
    return GraphDeps(
        embedder=embedder, llm=load_llm(settings), classifier=load_classifier(settings)
    )


async def update_page_safely(
    session: AsyncSession,
    settings: Settings,
    embedder: AsyncEmbedder | None,
    *,
    workspace_id: UUID,
    page_id: UUID,
    force: bool,
) -> GraphOutcome | None:
    if not graph_active(settings):
        return None
    try:
        async with session.begin_nested():
            return await update_page_graph(
                session,
                settings,
                workspace_id=workspace_id,
                page_id=page_id,
                force=force,
                deps=graph_deps(settings, embedder),
            )
    except Exception as exc:  # noqa: BLE001 - graph failures never fail indexing
        logger.warning(
            "graph update failed",
            extra={"page_id": str(page_id), "error_class": type(exc).__name__},
        )
        try:
            async with session.begin_nested():
                await mark_failed(session, workspace_id, page_id, _code(exc))
        except Exception:  # noqa: BLE001
            logger.warning("could not record graph failure", extra={"page_id": str(page_id)})
        return None


async def remove_pages_safely(
    session: AsyncSession, settings: Settings, workspace_id: UUID, page_ids: list[UUID]
) -> GraphOutcome | None:
    if not settings.graph_enabled:
        return None
    try:
        async with session.begin_nested():
            return await remove_pages(session, workspace_id, page_ids)
    except Exception as exc:  # noqa: BLE001
        logger.warning("graph archive cleanup failed", extra={"error_class": type(exc).__name__})
        return None


def _code(exc: Exception) -> str:
    name = "".join(f"_{c.lower()}" if c.isupper() else c for c in type(exc).__name__).lstrip("_")
    cleaned = "".join(c for c in name if c.isalnum() or c == "_")[:60] or "error"
    return cleaned if cleaned[0].isalpha() else f"e_{cleaned}"[:60]


async def run_graph_merges(ctx: dict[str, Any]) -> int:
    """ARQ cron job: execute approved merge candidates (bounded batch per run)."""
    settings: Settings = ctx["settings"]
    if not settings.graph_enabled:
        return 0
    factory: async_sessionmaker[AsyncSession] = ctx["session_factory"]
    async with factory() as session, session.begin():
        merged = await run_merges(session)
    if merged:
        logger.info("graph merges executed", extra={"merged": merged})
    return merged
