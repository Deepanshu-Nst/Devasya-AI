"""Membership lookup and role checks (service-layer permission matrix; RLS is the backstop)."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from devasya_api.core.errors import ForbiddenError, NotFoundError
from devasya_api.db.models import Membership
from devasya_api.domain.roles import Permission, Role, can


async def require_permission(
    session: AsyncSession, user_id: UUID, workspace_id: UUID, permission: Permission
) -> Role:
    """Return the caller's role. Non-members get 404, members lacking the permission 403."""
    value = (
        await session.execute(
            select(Membership.role).where(
                Membership.workspace_id == workspace_id, Membership.user_id == user_id
            )
        )
    ).scalar_one_or_none()
    if value is None:
        raise NotFoundError("Workspace not found.")
    role = Role(value)
    if not can(role, permission):
        raise ForbiddenError
    return role
