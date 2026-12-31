"""Privilege hardening found by the M2.1 role audit.

Revision ID: 0005
Revises: 0004

1. SECURITY DEFINER helpers were handed to their owner roles (``devasya_authz``,
   ``devasya_invites``) before ``REVOKE ... FROM PUBLIC`` / ``GRANT EXECUTE`` ran. After an
   ownership change only the new owner can change the ACL, so those statements were no-ops
   and the functions kept the default PUBLIC EXECUTE (the API role relied on it). Only roles
   with USAGE on ``app_security`` (app, authz, invites) could reach them, but the intended
   ACL is explicit. This revision switches to each owner role (the migrator has SET-only
   membership) to grant EXECUTE to ``devasya_app`` explicitly and revoke it from PUBLIC.
2. ``alembic_version`` was created while the M1 default privileges still granted DML to
   ``devasya_app`` (existing volumes only; fresh volumes never had it). The runtime roles
   must not be able to change the migration state.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from alembic import context, op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UPGRADE = """
SET LOCAL ROLE devasya_authz;
GRANT EXECUTE ON FUNCTION app_security.member_role(uuid) TO devasya_app;
GRANT EXECUTE ON FUNCTION app_security.shares_workspace(uuid) TO devasya_app;
REVOKE EXECUTE ON FUNCTION app_security.member_role(uuid) FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION app_security.shares_workspace(uuid) FROM PUBLIC;
RESET ROLE;

SET LOCAL ROLE devasya_invites;
GRANT EXECUTE ON FUNCTION app_security.preview_invitation(bytea) TO devasya_app;
GRANT EXECUTE ON FUNCTION app_security.accept_invitation(bytea, text) TO devasya_app;
REVOKE EXECUTE ON FUNCTION app_security.preview_invitation(bytea) FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION app_security.accept_invitation(bytea, text) FROM PUBLIC;
RESET ROLE;

REVOKE ALL ON alembic_version FROM PUBLIC, devasya_app, devasya_worker, devasya_collab;
"""

# Restores the previous (implicit PUBLIC) function ACLs; alembic_version stays locked.
_DOWNGRADE = """
SET LOCAL ROLE devasya_authz;
GRANT EXECUTE ON FUNCTION app_security.member_role(uuid) TO PUBLIC;
GRANT EXECUTE ON FUNCTION app_security.shares_workspace(uuid) TO PUBLIC;
REVOKE EXECUTE ON FUNCTION app_security.member_role(uuid) FROM devasya_app;
REVOKE EXECUTE ON FUNCTION app_security.shares_workspace(uuid) FROM devasya_app;
RESET ROLE;

SET LOCAL ROLE devasya_invites;
GRANT EXECUTE ON FUNCTION app_security.preview_invitation(bytea) TO PUBLIC;
GRANT EXECUTE ON FUNCTION app_security.accept_invitation(bytea, text) TO PUBLIC;
REVOKE EXECUTE ON FUNCTION app_security.preview_invitation(bytea) FROM devasya_app;
REVOKE EXECUTE ON FUNCTION app_security.accept_invitation(bytea, text) FROM devasya_app;
RESET ROLE;
"""


def _execute_script(sql: str) -> None:
    """Run a multi-statement script on the migration connection (see 0002)."""
    if context.is_offline_mode():
        op.execute(sql)
        return
    dbapi_connection: Any = op.get_bind().connection.dbapi_connection
    dbapi_connection.run_async(lambda driver: driver.execute(sql))


def upgrade() -> None:
    _execute_script(_UPGRADE)


def downgrade() -> None:
    _execute_script(_DOWNGRADE)
