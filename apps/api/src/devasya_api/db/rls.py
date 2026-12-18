"""Row level security request context.

Design (implemented in a later milestone together with the tables):

* The application connects as the restricted ``devasya_app`` role, which does not own tables
  and is therefore subject to RLS policies (no ``BYPASSRLS``).
* Policies read ``current_setting('app.user_id', true)`` and
  ``current_setting('app.workspace_id', true)``.
* :func:`set_request_context` sets both values with ``set_config(..., is_local => true)``,
  so they last only for the current transaction and cannot leak across pooled connections.
  It must be called at the start of every transaction that touches tenant data.

Not wired to any route in M1.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

_SET_CONTEXT = text(
    "SELECT set_config('app.user_id', :uid, true), set_config('app.workspace_id', :wid, true)"
)


async def set_request_context(session: AsyncSession, user_id: UUID, workspace_id: UUID) -> None:
    """Set transaction-scoped user and workspace identifiers for RLS policies."""
    await session.execute(_SET_CONTEXT, {"uid": str(user_id), "wid": str(workspace_id)})
