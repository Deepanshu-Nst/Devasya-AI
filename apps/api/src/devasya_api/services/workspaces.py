"""Users, bootstrap and workspaces."""

from __future__ import annotations

import re
from uuid import UUID, uuid4

from sqlalchemy import func, insert, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from devasya_api.auth.protocols import Principal
from devasya_api.core.errors import ConflictError, ForbiddenError, NotFoundError
from devasya_api.db.errors import mapped_db_errors
from devasya_api.db.models import Membership, User, Workspace
from devasya_api.domain.roles import Permission, Role
from devasya_api.domain.schemas import MeResponse, Paginated, UserProfile, WorkspaceSummary
from devasya_api.services import events
from devasya_api.services.access import require_permission
from devasya_api.services.pagination import decode_time_cursor, encode_cursor

_LOCK_BOOTSTRAP = text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))")


def _slug(name: str, *, personal: bool) -> str:
    suffix = uuid4().hex[:10]
    if personal:
        return f"personal-{suffix}"
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40].strip("-")
    return f"{base}-{suffix}" if base else f"workspace-{suffix}"


async def ensure_user(session: AsyncSession, principal: Principal) -> User:
    """Upsert the caller's own profile from verified claims (RLS: id = current user)."""
    insert_stmt = pg_insert(User).values(
        id=principal.user_id,
        email=principal.email,
        display_name=principal.display_name,
        avatar_url=principal.avatar_url,
        last_seen_at=func.now(),
    )
    stmt = insert_stmt.on_conflict_do_update(
        index_elements=[User.id],
        set_={
            "email": func.coalesce(insert_stmt.excluded.email, User.email),
            "display_name": func.coalesce(insert_stmt.excluded.display_name, User.display_name),
            "avatar_url": func.coalesce(insert_stmt.excluded.avatar_url, User.avatar_url),
            "last_seen_at": func.now(),
        },
    ).returning(User)
    with mapped_db_errors():
        user: User = (await session.execute(stmt)).scalar_one()
        return user


async def _create_workspace(
    session: AsyncSession, owner_id: UUID, name: str, *, personal: bool, sample: bool = False
) -> UUID:
    workspace_id = uuid4()
    with mapped_db_errors():
        await session.execute(
            insert(Workspace).values(
                id=workspace_id,
                name=name,
                slug=_slug(name, personal=personal),
                owner_user_id=owner_id,
                is_personal=personal,
                **({"is_sample": True} if sample else {}),
            )
        )
        await session.execute(
            insert(Membership).values(
                workspace_id=workspace_id, user_id=owner_id, role=Role.OWNER.value
            )
        )
        await events.record_event(
            session,
            workspace_id=workspace_id,
            actor_user_id=owner_id,
            aggregate_type="workspace",
            aggregate_id=workspace_id,
            event_type=events.WORKSPACE_CREATED,
            payload={"workspace_id": workspace_id, "is_personal": personal},
        )
    return workspace_id


def _to_summary(workspace: Workspace, role: str) -> WorkspaceSummary:
    return WorkspaceSummary(
        id=workspace.id,
        name=workspace.name,
        slug=workspace.slug,
        is_personal=workspace.is_personal,
        is_sample=workspace.is_sample,
        role=Role(role),
        created_at=workspace.created_at,
        updated_at=workspace.updated_at,
    )


async def list_all_workspaces(session: AsyncSession, user_id: UUID) -> list[WorkspaceSummary]:
    rows = await session.execute(
        select(Workspace, Membership.role)
        .join(Membership, Membership.workspace_id == Workspace.id)
        # M9: a dismissed sample workspace is hidden (it can be restored from Home).
        .where(Membership.user_id == user_id, Workspace.sample_dismissed_at.is_(None))
        .order_by(Workspace.created_at, Workspace.id)
    )
    return [_to_summary(w, r) for w, r in rows.all()]


async def _me(session: AsyncSession, user: User) -> MeResponse:
    workspaces = await list_all_workspaces(session, user.id)
    default = next((w.id for w in workspaces if w.is_personal), None)
    return MeResponse(
        user=UserProfile.model_validate(user), workspaces=workspaces, default_workspace_id=default
    )


async def bootstrap(session: AsyncSession, principal: Principal) -> MeResponse:
    """Idempotent onboarding: user upsert + exactly one personal workspace.

    Concurrent calls serialise on a per-user advisory lock; the partial unique index
    ``uq_workspaces_personal_owner`` is the backstop if the lock were ever bypassed.
    """
    user = await ensure_user(session, principal)
    await session.execute(_LOCK_BOOTSTRAP, {"key": f"devasya.bootstrap:{user.id}"})
    existing = (
        await session.execute(
            select(Workspace.id).where(
                Workspace.owner_user_id == user.id, Workspace.is_personal.is_(True)
            )
        )
    ).scalar_one_or_none()
    if existing is None:
        name = f"{user.display_name}'s workspace" if user.display_name else "Personal"
        await _create_workspace(session, user.id, name[:100], personal=True)
    return await _me(session, user)


async def get_me(session: AsyncSession, principal: Principal) -> MeResponse:
    user = (
        await session.execute(select(User).where(User.id == principal.user_id))
    ).scalar_one_or_none()
    if user is None:
        raise NotFoundError("User has not been bootstrapped.")
    return await _me(session, user)


async def create_workspace(
    session: AsyncSession, principal: Principal, name: str
) -> WorkspaceSummary:
    user = await ensure_user(session, principal)
    workspace_id = await _create_workspace(session, user.id, name, personal=False)
    return await get_workspace(session, principal.user_id, workspace_id)


async def get_workspace(
    session: AsyncSession, user_id: UUID, workspace_id: UUID
) -> WorkspaceSummary:
    await require_permission(session, user_id, workspace_id, Permission.READ_WORKSPACE)
    row = (
        await session.execute(
            select(Workspace, Membership.role)
            .join(Membership, Membership.workspace_id == Workspace.id)
            .where(Workspace.id == workspace_id, Membership.user_id == user_id)
        )
    ).one_or_none()
    if row is None:
        raise NotFoundError("Workspace not found.")
    return _to_summary(*row)


async def list_workspaces_page(
    session: AsyncSession, user_id: UUID, limit: int, cursor: str | None
) -> Paginated[WorkspaceSummary]:
    stmt = (
        select(Workspace, Membership.role)
        .join(Membership, Membership.workspace_id == Workspace.id)
        .where(Membership.user_id == user_id)
        .order_by(Workspace.created_at, Workspace.id)
        .limit(limit + 1)
    )
    if cursor:
        created_at, row_id = decode_time_cursor(cursor)
        stmt = stmt.where(
            (Workspace.created_at > created_at)
            | ((Workspace.created_at == created_at) & (Workspace.id > row_id))
        )
    rows = (await session.execute(stmt)).all()
    page = rows[:limit]
    next_cursor = None
    if len(rows) > limit:
        last = page[-1][0]
        next_cursor = encode_cursor(last.created_at, last.id)
    return Paginated[WorkspaceSummary](
        items=[_to_summary(w, r) for w, r in page], next_cursor=next_cursor
    )


# ------------------------------------------------------------------------------ M9 samples
SAMPLE_WORKSPACE_NAME = "Sample workspace (demo content)"


async def ensure_sample_workspace(
    session: AsyncSession, principal: Principal
) -> tuple[WorkspaceSummary, bool]:
    """The caller's own sample workspace: ``(summary, created)``.

    Always a separate workspace (``is_sample``), never the user's own data. A dismissed
    sample is restored instead of creating another one (one sample per owner, enforced by
    ``uq_workspaces_sample_owner``).
    """
    user = await ensure_user(session, principal)
    await session.execute(_LOCK_BOOTSTRAP, {"key": f"devasya.sample:{user.id}"})
    existing = (
        await session.execute(
            select(Workspace).where(
                Workspace.owner_user_id == user.id, Workspace.is_sample.is_(True)
            )
        )
    ).scalar_one_or_none()
    created = existing is None
    if existing is None:
        workspace_id = await _create_workspace(
            session, user.id, SAMPLE_WORKSPACE_NAME, personal=False, sample=True
        )
    else:
        workspace_id = existing.id
        if existing.sample_dismissed_at is not None:
            await session.execute(
                update(Workspace)
                .where(Workspace.id == workspace_id)
                .values(sample_dismissed_at=None)
            )
    row = (
        await session.execute(
            select(Workspace, Membership.role)
            .join(Membership, Membership.workspace_id == Workspace.id)
            .where(Workspace.id == workspace_id, Membership.user_id == user.id)
            .execution_options(populate_existing=True)
        )
    ).one()
    return _to_summary(row[0], row[1]), created


class NotSampleWorkspaceError(ConflictError):
    def __init__(self) -> None:
        super().__init__(
            "Only the sample workspace can be removed here.", code="not_sample_workspace"
        )


async def dismiss_sample_workspace(
    session: AsyncSession, user_id: UUID, workspace_id: UUID
) -> None:
    """Hide a sample workspace the caller owns (reversible; nothing is deleted)."""
    role = await require_permission(session, user_id, workspace_id, Permission.READ_WORKSPACE)
    workspace = (
        await session.execute(select(Workspace).where(Workspace.id == workspace_id))
    ).scalar_one_or_none()
    if workspace is None:
        raise NotFoundError("Workspace not found.")
    if not workspace.is_sample:
        raise NotSampleWorkspaceError
    if role != Role.OWNER:
        raise ForbiddenError("Only the owner can remove the sample workspace.")
    await session.execute(
        update(Workspace)
        .where(Workspace.id == workspace_id, Workspace.is_sample.is_(True))
        .values(sample_dismissed_at=func.now())
    )
