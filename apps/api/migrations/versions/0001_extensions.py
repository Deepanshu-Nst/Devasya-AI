"""Enable required PostgreSQL extensions: vector, pg_trgm, citext.

Revision ID: 0001
Revises:
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_EXTENSIONS = ("vector", "pg_trgm", "citext")

# `vector` is not a trusted extension, so a non-superuser migration role cannot own it.
# It is provisioned by the platform (infra/docker/postgres/init locally, the Neon
# owner role in production); CREATE EXTENSION IF NOT EXISTS is then a no-op here.
# Downgrade therefore leaves it in place and only drops what this revision owns.
_PROVISIONED_BY_PLATFORM = frozenset({"vector"})


def upgrade() -> None:
    for name in _EXTENSIONS:
        op.execute(f"CREATE EXTENSION IF NOT EXISTS {name}")


def downgrade() -> None:
    # No tables exist yet, so nothing can depend on these. Once tables use them, dropping
    # an extension would fail (no CASCADE) rather than destroy data.
    for name in reversed(_EXTENSIONS):
        if name in _PROVISIONED_BY_PLATFORM:
            continue
        op.execute(f"DROP EXTENSION IF EXISTS {name}")
