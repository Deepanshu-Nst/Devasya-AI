"""Tree queries and tree-wide locking for pages."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import exists, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from devasya_api.db.models import Page
from devasya_api.domain.schemas import Ancestor

# Same key as app_security.pages_guard_hierarchy(), so API code and the trigger serialise
# on one lock per workspace (advisory transaction locks are re-entrant within a session).
_LOCK_TREE = text(
    "SELECT pg_advisory_xact_lock(hashtextextended('devasya.pages.tree:' || :workspace_id, 0))"
)

_ANCESTORS = text(
    """
    WITH RECURSIVE anc(id, parent_page_id, title, icon, depth) AS (
        SELECT p.id, p.parent_page_id, p.title, p.icon, 1
        FROM pages AS p WHERE p.workspace_id = :workspace_id AND p.id = :start_id
        UNION ALL
        SELECT p.id, p.parent_page_id, p.title, p.icon, a.depth + 1
        FROM pages AS p JOIN anc AS a ON p.id = a.parent_page_id
        WHERE p.workspace_id = :workspace_id AND a.depth < 1000
    )
    SELECT id, title, icon FROM anc ORDER BY depth DESC
    """
)

_SUBTREE = text(
    """
    WITH RECURSIVE sub(id, depth) AS (
        SELECT p.id, 1 FROM pages AS p
        WHERE p.workspace_id = :workspace_id AND p.id = :root_id AND p.archived_at IS NULL
        UNION ALL
        SELECT p.id, s.depth + 1 FROM pages AS p JOIN sub AS s ON p.parent_page_id = s.id
        WHERE p.workspace_id = :workspace_id AND p.archived_at IS NULL AND s.depth < 1000
    )
    SELECT id FROM sub ORDER BY depth, id
    """
)


async def lock_tree(session: AsyncSession, workspace_id: UUID) -> None:
    await session.execute(_LOCK_TREE, {"workspace_id": str(workspace_id)})


def has_children_expr() -> object:
    child = aliased(Page)
    return exists().where(child.parent_page_id == Page.id, child.archived_at.is_(None))


async def ancestors_of(
    session: AsyncSession, workspace_id: UUID, parent_page_id: UUID | None
) -> list[Ancestor]:
    """Ancestors, root first, starting at ``parent_page_id`` (the page's own parent)."""
    if parent_page_id is None:
        return []
    rows = await session.execute(
        _ANCESTORS, {"workspace_id": workspace_id, "start_id": parent_page_id}
    )
    return [Ancestor(id=r.id, title=r.title, icon=r.icon) for r in rows]


async def subtree_ids(session: AsyncSession, workspace_id: UUID, root_id: UUID) -> list[UUID]:
    rows = await session.execute(_SUBTREE, {"workspace_id": workspace_id, "root_id": root_id})
    return [r.id for r in rows]


async def active_siblings(
    session: AsyncSession, workspace_id: UUID, parent_page_id: UUID | None, *, exclude: UUID | None
) -> list[tuple[UUID, int]]:
    """Non-archived children of a parent, ordered by (position, id)."""
    stmt = select(Page.id, Page.position).where(
        Page.workspace_id == workspace_id, Page.archived_at.is_(None)
    )
    stmt = stmt.where(
        Page.parent_page_id.is_(None)
        if parent_page_id is None
        else Page.parent_page_id == parent_page_id
    )
    if exclude is not None:
        stmt = stmt.where(Page.id != exclude)
    rows = await session.execute(stmt.order_by(Page.position, Page.id))
    return [(r.id, r.position) for r in rows]


async def renumber(
    session: AsyncSession,
    workspace_id: UUID,
    siblings: list[tuple[UUID, int]],
    positions: list[int],
) -> None:
    for (page_id, old), new in zip(siblings, positions, strict=True):
        if old != new:
            await session.execute(
                update(Page)
                .where(Page.workspace_id == workspace_id, Page.id == page_id)
                .values(position=new)
                .execution_options(synchronize_session=False)
            )
