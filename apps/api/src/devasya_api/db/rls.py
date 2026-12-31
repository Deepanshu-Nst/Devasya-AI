"""Row level security request context.

* The application connects as the restricted ``devasya_app`` role, which does not own tables
  and is subject to FORCE ROW LEVEL SECURITY (no ``BYPASSRLS``).
* Policies read the verified user id through ``app_security.current_user_id()``, which reads
  ``current_setting('app.user_id', true)``. ``app.workspace_id`` is an optional hint that no
  policy trusts.
* :func:`set_request_context` uses ``set_config(..., is_local => true)``, so values last only
  for the current transaction and cannot leak across pooled connections. It must run at the
  start of every transaction that touches tenant data (see ``db.tenant``).
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

_SET_USER = text("SELECT set_config('app.user_id', :uid, true)")
_SET_USER_WORKSPACE = text(
    "SELECT set_config('app.user_id', :uid, true), set_config('app.workspace_id', :wid, true)"
)


async def set_request_context(
    session: AsyncSession, user_id: UUID, workspace_id: UUID | None = None
) -> None:
    """Set transaction-scoped user (and optionally workspace) identifiers for RLS."""
    if workspace_id is None:
        await session.execute(_SET_USER, {"uid": str(user_id)})
    else:
        await session.execute(_SET_USER_WORKSPACE, {"uid": str(user_id), "wid": str(workspace_id)})
