"""Page operations. Every mutation writes its outbox event in the same transaction."""

from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID, uuid4

from sqlalchemy import func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from devasya_api.auth.protocols import Principal
from devasya_api.core.errors import AppError, NotFoundError
from devasya_api.db.errors import mapped_db_errors
from devasya_api.db.models import Page, PageDocument
from devasya_api.domain.roles import Permission, Role, can
from devasya_api.domain.schemas import (
    PageCreate,
    PageDetail,
    PageMove,
    PageNode,
    PageUpdate,
    Paginated,
    RecentPage,
    RecentPages,
)
from devasya_api.services import events, page_tree
from devasya_api.services.access import require_permission
from devasya_api.services.pagination import decode_int_cursor, encode_cursor
from devasya_api.services.positions import plan_position

# Payload ceiling is 8 KiB; ~45 bytes per id leaves room for this many ids.
_MAX_EVENT_IDS = 100


def _invalid(message: str) -> AppError:
    return AppError(message, code="validation_error", status_code=422)


def document_name(workspace_id: UUID, page_id: UUID) -> str:
    return f"workspace/{workspace_id}/page/{page_id}"


async def _load_page(
    session: AsyncSession, workspace_id: UUID, page_id: UUID, *, for_update: bool = False
) -> Page:
    stmt = select(Page).where(
        Page.workspace_id == workspace_id, Page.id == page_id, Page.archived_at.is_(None)
    )
    if for_update:
        stmt = stmt.with_for_update()
    page = (await session.execute(stmt)).scalar_one_or_none()
    if page is None:
        raise NotFoundError("Page not found.")
    return page


async def _require_parent(
    session: AsyncSession, workspace_id: UUID, parent_page_id: UUID | None
) -> None:
    if parent_page_id is not None:
        await _load_page(session, workspace_id, parent_page_id)  # same workspace, not archived


async def _has_children(session: AsyncSession, page_id: UUID) -> bool:
    row = (
        await session.execute(
            select(Page.id)
            .where(Page.parent_page_id == page_id, Page.archived_at.is_(None))
            .limit(1)
        )
    ).first()
    return row is not None


async def _detail(session: AsyncSession, page: Page, role: Role) -> PageDetail:
    return PageDetail(
        id=page.id,
        workspace_id=page.workspace_id,
        parent_page_id=page.parent_page_id,
        title=page.title,
        icon=page.icon,
        position=page.position,
        has_children=await _has_children(session, page.id),
        created_at=page.created_at,
        updated_at=page.updated_at,
        origin=page.origin,
        created_by=page.created_by,
        archived_at=page.archived_at,
        ancestors=await page_tree.ancestors_of(session, page.workspace_id, page.parent_page_id),
        document_name=document_name(page.workspace_id, page.id),
        can_edit=can(role, Permission.EDIT_PAGES),
    )


async def _place(
    session: AsyncSession,
    workspace_id: UUID,
    parent_page_id: UUID | None,
    *,
    moving: UUID | None,
    after: UUID | None,
    before: UUID | None,
) -> int:
    """Compute (and, if needed, renumber siblings for) the position of a page. Tree is locked."""
    siblings = await page_tree.active_siblings(
        session, workspace_id, parent_page_id, exclude=moving
    )
    ids = [sid for sid, _ in siblings]
    if after is not None:
        if after not in ids:
            raise _invalid("after_page_id must be a sibling under the target parent.")
        index = ids.index(after) + 1
        if before is not None and (index >= len(ids) or ids[index] != before):
            raise _invalid("before_page_id must directly follow after_page_id.")
    elif before is not None:
        if before not in ids:
            raise _invalid("before_page_id must be a sibling under the target parent.")
        index = ids.index(before)
    else:
        index = len(ids)
    plan = plan_position([pos for _, pos in siblings], index)
    if plan.renumbered is not None:
        await page_tree.renumber(session, workspace_id, siblings, plan.renumbered)
    return plan.position


async def create_page(
    session: AsyncSession,
    principal: Principal,
    workspace_id: UUID,
    body: PageCreate,
    *,
    page_id: UUID | None = None,
    origin: str | None = None,
) -> PageDetail:
    """Create a page. ``page_id`` lets a changeset pre-allocate the id (default: new uuid4).

    ``origin`` records provenance for captured, imported and sample pages (M9)."""
    user_id = principal.user_id
    role = await require_permission(session, user_id, workspace_id, Permission.EDIT_PAGES)
    await page_tree.lock_tree(session, workspace_id)
    await _require_parent(session, workspace_id, body.parent_page_id)
    position = await _place(
        session,
        workspace_id,
        body.parent_page_id,
        moving=None,
        after=body.after_page_id,
        before=None,
    )
    page_id = page_id or uuid4()
    with mapped_db_errors():
        await session.execute(
            insert(Page).values(
                id=page_id,
                workspace_id=workspace_id,
                parent_page_id=body.parent_page_id,
                title=body.title,
                icon=body.icon,
                position=position,
                created_by=user_id,
                **({"origin": origin} if origin is not None else {}),
            )
        )
        await session.execute(
            insert(PageDocument).values(id=uuid4(), workspace_id=workspace_id, page_id=page_id)
        )
        await events.record_event(
            session,
            workspace_id=workspace_id,
            actor_user_id=user_id,
            aggregate_type="page",
            aggregate_id=page_id,
            event_type=events.PAGE_CREATED,
            payload={"page_id": page_id, "parent_page_id": body.parent_page_id},
        )
    return await _detail(session, await _load_page(session, workspace_id, page_id), role)


async def get_page(
    session: AsyncSession, user_id: UUID, workspace_id: UUID, page_id: UUID
) -> PageDetail:
    role = await require_permission(session, user_id, workspace_id, Permission.READ_WORKSPACE)
    return await _detail(session, await _load_page(session, workspace_id, page_id), role)


async def list_children(
    session: AsyncSession,
    user_id: UUID,
    workspace_id: UUID,
    parent_id: UUID | None,
    limit: int,
    cursor: str | None,
) -> Paginated[PageNode]:
    await require_permission(session, user_id, workspace_id, Permission.READ_WORKSPACE)
    if parent_id is not None:
        await _load_page(session, workspace_id, parent_id)
    stmt = (
        select(Page, page_tree.has_children_expr().label("has_children"))  # type: ignore[attr-defined]
        .where(Page.workspace_id == workspace_id, Page.archived_at.is_(None))
        .where(
            Page.parent_page_id.is_(None) if parent_id is None else Page.parent_page_id == parent_id
        )
        .order_by(Page.position, Page.id)
        .limit(limit + 1)
    )
    if cursor:
        position, row_id = decode_int_cursor(cursor)
        stmt = stmt.where(
            (Page.position > position) | ((Page.position == position) & (Page.id > row_id))
        )
    rows = (await session.execute(stmt)).all()
    window = rows[:limit]
    next_cursor = None
    if len(rows) > limit:
        last = window[-1][0]
        next_cursor = encode_cursor(last.position, last.id)
    items = [
        PageNode(
            id=p.id,
            workspace_id=p.workspace_id,
            parent_page_id=p.parent_page_id,
            title=p.title,
            icon=p.icon,
            position=p.position,
            has_children=has_children,
            created_at=p.created_at,
            updated_at=p.updated_at,
            origin=p.origin,
        )
        for p, has_children in window
    ]
    return Paginated[PageNode](items=items, next_cursor=next_cursor)


async def update_page(
    session: AsyncSession,
    principal: Principal,
    workspace_id: UUID,
    page_id: UUID,
    body: PageUpdate,
) -> PageDetail:
    user_id = principal.user_id
    role = await require_permission(session, user_id, workspace_id, Permission.EDIT_PAGES)
    if body.move is not None:
        await page_tree.lock_tree(session, workspace_id)
    page = await _load_page(session, workspace_id, page_id, for_update=True)

    values: dict[str, object] = {}
    fields: list[str] = []
    if "title" in body.model_fields_set and body.title is not None and body.title != page.title:
        values["title"] = body.title
        fields.append("title")
    if "icon" in body.model_fields_set and body.icon != page.icon:
        values["icon"] = body.icon
        fields.append("icon")

    from_parent = page.parent_page_id
    move: PageMove | None = body.move
    if move is not None:
        await _require_parent(session, workspace_id, move.parent_page_id)
        values["position"] = await _place(
            session,
            workspace_id,
            move.parent_page_id,
            moving=page_id,
            after=move.after_page_id,
            before=move.before_page_id,
        )
        values["parent_page_id"] = move.parent_page_id

    if not values:
        return await _detail(session, page, role)
    with mapped_db_errors():
        await session.execute(
            update(Page)
            .where(Page.workspace_id == workspace_id, Page.id == page_id)
            .values(**values)
            .execution_options(synchronize_session=False)
        )
        if fields:
            await events.record_event(
                session,
                workspace_id=workspace_id,
                actor_user_id=user_id,
                aggregate_type="page",
                aggregate_id=page_id,
                event_type=events.PAGE_UPDATED,
                payload={"page_id": page_id, "fields": fields},
            )
        if move is not None:
            await events.record_event(
                session,
                workspace_id=workspace_id,
                actor_user_id=user_id,
                aggregate_type="page",
                aggregate_id=page_id,
                event_type=events.PAGE_MOVED,
                payload={
                    "page_id": page_id,
                    "from_parent_page_id": from_parent,
                    "to_parent_page_id": move.parent_page_id,
                },
            )
    session.expire_all()
    return await _detail(session, await _load_page(session, workspace_id, page_id), role)


async def archive_page(
    session: AsyncSession, principal: Principal, workspace_id: UUID, page_id: UUID
) -> None:
    """Archive the page and all descendants in one transaction (no physical delete)."""
    user_id = principal.user_id
    await require_permission(session, user_id, workspace_id, Permission.EDIT_PAGES)
    await page_tree.lock_tree(session, workspace_id)
    await _load_page(session, workspace_id, page_id)
    ids = await page_tree.subtree_ids(session, workspace_id, page_id)
    with mapped_db_errors():
        await session.execute(
            update(Page)
            .where(Page.workspace_id == workspace_id, Page.id.in_(ids))
            .values(archived_at=func.now())
            .execution_options(synchronize_session=False)
        )
        payload: dict[str, object] = {"page_id": page_id, "archived_page_ids": ids[:_MAX_EVENT_IDS]}
        if len(ids) > _MAX_EVENT_IDS:
            payload["truncated"] = True
            payload["archived_count"] = len(ids)
        await events.record_event(
            session,
            workspace_id=workspace_id,
            actor_user_id=user_id,
            aggregate_type="page",
            aggregate_id=page_id,
            event_type=events.PAGE_ARCHIVED,
            payload=payload,
        )


async def restore_subtree(
    session: AsyncSession, principal: Principal, workspace_id: UUID, page_ids: Sequence[UUID]
) -> None:
    """Undo of :func:`archive_page`: un-archive ``page_ids`` (root first, then descendants).

    The root goes to the end of its old parent's children (or the top level when that parent
    is itself archived or gone), because its old position may be taken. Descendants keep their
    positions. Emits ``page.updated`` so the index picks the page up again.
    """
    if not page_ids:
        raise _invalid("page_ids must not be empty.")
    user_id = principal.user_id
    await require_permission(session, user_id, workspace_id, Permission.EDIT_PAGES)
    await page_tree.lock_tree(session, workspace_id)
    root_id = page_ids[0]
    rows = (
        await session.execute(
            select(Page.id, Page.parent_page_id, Page.archived_at).where(
                Page.workspace_id == workspace_id, Page.id.in_(list(page_ids))
            )
        )
    ).all()
    by_id = {r.id: r for r in rows}
    root = by_id.get(root_id)
    if root is None:
        raise NotFoundError("Page not found.")
    if root.archived_at is None:
        return  # already restored (idempotent)
    parent = root.parent_page_id
    if parent is not None:
        parent_active = (
            await session.execute(
                select(Page.id).where(
                    Page.workspace_id == workspace_id,
                    Page.id == parent,
                    Page.archived_at.is_(None),
                )
            )
        ).first()
        if parent_active is None:
            parent = None
    with mapped_db_errors():
        position = await _place(
            session, workspace_id, parent, moving=root_id, after=None, before=None
        )
        await session.execute(
            update(Page)
            .where(Page.workspace_id == workspace_id, Page.id == root_id)
            .values(archived_at=None, parent_page_id=parent, position=position)
            .execution_options(synchronize_session=False)
        )
        rest = [pid for pid in page_ids[1:] if pid in by_id]
        if rest:
            await session.execute(
                update(Page)
                .where(Page.workspace_id == workspace_id, Page.id.in_(rest))
                .values(archived_at=None)
                .execution_options(synchronize_session=False)
            )
        await events.record_event(
            session,
            workspace_id=workspace_id,
            actor_user_id=user_id,
            aggregate_type="page",
            aggregate_id=root_id,
            event_type=events.PAGE_UPDATED,
            payload={"page_id": root_id, "fields": ["title"]},
        )


async def recent_pages(
    session: AsyncSession,
    user_id: UUID,
    workspace_id: UUID,
    limit: int,
    origin: str | None = None,
) -> RecentPages:
    """Non-archived pages by latest change: title/move (``pages.updated_at``) or content
    (``page_documents.updated_at``, bumped by every collab store)."""
    await require_permission(session, user_id, workspace_id, Permission.READ_WORKSPACE)
    activity = func.greatest(
        Page.updated_at, func.coalesce(PageDocument.updated_at, Page.updated_at)
    )
    stmt = (
        select(Page, activity.label("activity"))
        .outerjoin(
            PageDocument,
            (PageDocument.page_id == Page.id) & (PageDocument.workspace_id == Page.workspace_id),
        )
        .where(Page.workspace_id == workspace_id, Page.archived_at.is_(None))
        .order_by(activity.desc(), Page.id)
        .limit(limit)
    )
    if origin is not None:
        stmt = stmt.where(Page.origin == origin)
    rows = (await session.execute(stmt)).all()
    return RecentPages(
        items=[
            RecentPage(
                id=p.id,
                workspace_id=p.workspace_id,
                parent_page_id=p.parent_page_id,
                title=p.title,
                icon=p.icon,
                origin=p.origin,
                created_at=p.created_at,
                updated_at=at,
            )
            for p, at in rows
        ]
    )
