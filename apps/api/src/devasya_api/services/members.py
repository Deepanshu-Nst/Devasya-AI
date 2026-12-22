"""Membership management (owners only; RLS and DB triggers are the backstop)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import ColumnElement, Select, case, delete, select, tuple_, update
from sqlalchemy.ext.asyncio import AsyncSession

from devasya_api.core.errors import ConflictError, NotFoundError
from devasya_api.db.errors import mapped_db_errors
from devasya_api.db.models import Membership, User
from devasya_api.domain.members import Member
from devasya_api.domain.roles import Permission, Role
from devasya_api.domain.schemas import Paginated
from devasya_api.services.access import require_permission
from devasya_api.services.pagination import decode_int_cursor, encode_cursor

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_TIME_BITS = 52  # epoch microseconds stay below 2**52 until the year 2112

_ROLE_RANK = case(
    (Membership.role == Role.OWNER.value, 0),
    (Membership.role == Role.EDITOR.value, 1),
    else_=2,
)


def _pack_key(role: str, joined_at: datetime) -> int:
    """Fold (role rank, joined_at) into the single integer the shared cursor carries."""
    rank = {Role.OWNER.value: 0, Role.EDITOR.value: 1}.get(role, 2)
    micros = (joined_at - _EPOCH) // timedelta(microseconds=1)
    return (rank << _TIME_BITS) | micros


def _unpack_key(key: int) -> tuple[int, datetime]:
    rank, micros = key >> _TIME_BITS, key & ((1 << _TIME_BITS) - 1)
    return rank, _EPOCH + timedelta(microseconds=micros)


def _member_query(workspace_id: UUID) -> Select[tuple[Membership, User]]:
    return (
        select(Membership, User)
        .outerjoin(User, User.id == Membership.user_id)
        .where(Membership.workspace_id == workspace_id)
    )


def _to_member(row: tuple[Membership, User | None], caller: UUID, show_email: bool) -> Member:
    membership, user = row
    return Member(
        user_id=membership.user_id,
        display_name=user.display_name if user else None,
        avatar_url=user.avatar_url if user else None,
        email=user.email if user and show_email else None,
        role=Role(membership.role),
        joined_at=membership.created_at,
        is_current_user=membership.user_id == caller,
    )


async def list_members(
    session: AsyncSession, caller: UUID, workspace_id: UUID, limit: int, cursor: str | None
) -> Paginated[Member]:
    role = await require_permission(session, caller, workspace_id, Permission.READ_WORKSPACE)
    stmt = _member_query(workspace_id).order_by(
        _ROLE_RANK, Membership.created_at, Membership.user_id
    )
    if cursor:
        key, last_id = decode_int_cursor(cursor)
        rank, joined = _unpack_key(key)
        after: ColumnElement[bool] = tuple_(
            _ROLE_RANK, Membership.created_at, Membership.user_id
        ) > (
            rank,
            joined,
            last_id,
        )
        stmt = stmt.where(after)
    rows = (await session.execute(stmt.limit(limit + 1))).tuples().all()
    page = rows[:limit]
    next_cursor = None
    if len(rows) > limit:
        last = page[-1][0]
        next_cursor = encode_cursor(_pack_key(last.role, last.created_at), last.user_id)
    return Paginated[Member](
        items=[_to_member(r, caller, role is Role.OWNER) for r in page], next_cursor=next_cursor
    )


async def _target(session: AsyncSession, workspace_id: UUID, user_id: UUID) -> Membership:
    membership = (
        await session.execute(
            select(Membership).where(
                Membership.workspace_id == workspace_id, Membership.user_id == user_id
            )
        )
    ).scalar_one_or_none()
    if membership is None:
        raise NotFoundError("Member not found.")
    if membership.role == Role.OWNER.value:
        raise ConflictError("Owners cannot be changed or removed.", code="owner_protected")
    return membership


async def update_member_role(
    session: AsyncSession, caller: UUID, workspace_id: UUID, user_id: UUID, role: Role
) -> Member:
    await require_permission(session, caller, workspace_id, Permission.MANAGE_MEMBERS)
    await _target(session, workspace_id, user_id)
    with mapped_db_errors():
        result = await session.execute(
            update(Membership)
            .where(Membership.workspace_id == workspace_id, Membership.user_id == user_id)
            .values(role=role.value)
        )
    if result.rowcount == 0:  # type: ignore[attr-defined]
        raise NotFoundError("Member not found.")
    row = (
        await session.execute(_member_query(workspace_id).where(Membership.user_id == user_id))
    ).one()
    return _to_member((row[0], row[1]), caller, True)


async def remove_member(
    session: AsyncSession, caller: UUID, workspace_id: UUID, user_id: UUID
) -> None:
    await require_permission(session, caller, workspace_id, Permission.MANAGE_MEMBERS)
    await _target(session, workspace_id, user_id)
    with mapped_db_errors():
        await session.execute(
            delete(Membership).where(
                Membership.workspace_id == workspace_id, Membership.user_id == user_id
            )
        )
