"""M9 productization: queue-scoped agent runs, page provenance, sample workspaces.

Revision ID: 0008
Revises: 0007

Additive only (no data rewrite):

* ``agent_runs.queue_name``: the ARQ queue (= environment) that owns a run. The API stamps it
  at creation and when a user retries a run; workers claim and sweep only runs of their own
  queue. Existing rows stay NULL: they belong to an unknown environment and are never
  resumed automatically (a user retry adopts them into the retrying API's queue).
* ``pages.origin``: provenance of a page's creation for the Capture list and demo content
  (``capture`` = quick note, ``import`` = imported text/Markdown file, ``sample`` = synthetic
  demo content). NULL for pages created in the editor, by agents or before M9.
* ``workspaces.is_sample`` / ``sample_dismissed_at``: a sample workspace holds only synthetic
  demo content and is always separate from the user's own workspaces. ``is_sample`` is set
  once at creation and is never updatable. Dismissing a sample hides it (reversible); nothing
  is deleted.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from alembic import context, op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UPGRADE = """
ALTER TABLE agent_runs ADD COLUMN queue_name text;
ALTER TABLE agent_runs ADD CONSTRAINT ck_agent_runs_queue_name
    CHECK (queue_name IS NULL OR length(queue_name) BETWEEN 1 AND 128);
CREATE INDEX ix_agent_runs_queue_active ON agent_runs (queue_name, created_at)
    WHERE status IN ('queued', 'planning', 'running', 'waiting_approval', 'failed');

ALTER TABLE pages ADD COLUMN origin text;
ALTER TABLE pages ADD CONSTRAINT ck_pages_origin
    CHECK (origin IS NULL OR origin IN ('capture', 'import', 'sample'));
CREATE INDEX ix_pages_workspace_recent ON pages (workspace_id, updated_at DESC)
    WHERE archived_at IS NULL;

ALTER TABLE workspaces ADD COLUMN is_sample boolean NOT NULL DEFAULT false;
ALTER TABLE workspaces ADD COLUMN sample_dismissed_at timestamptz;
ALTER TABLE workspaces ADD CONSTRAINT ck_workspaces_sample_not_personal
    CHECK (NOT (is_sample AND is_personal));
ALTER TABLE workspaces ADD CONSTRAINT ck_workspaces_dismiss_only_sample
    CHECK (sample_dismissed_at IS NULL OR is_sample);
CREATE UNIQUE INDEX uq_workspaces_sample_owner ON workspaces (owner_user_id) WHERE is_sample;

GRANT INSERT (queue_name) ON agent_runs TO devasya_app;
GRANT UPDATE (queue_name) ON agent_runs TO devasya_app;
GRANT INSERT (origin) ON pages TO devasya_app;
GRANT INSERT (is_sample) ON workspaces TO devasya_app;
GRANT UPDATE (sample_dismissed_at) ON workspaces TO devasya_app;
"""

_DOWNGRADE = """
REVOKE UPDATE (sample_dismissed_at) ON workspaces FROM devasya_app;
REVOKE INSERT (is_sample) ON workspaces FROM devasya_app;
REVOKE INSERT (origin) ON pages FROM devasya_app;
REVOKE UPDATE (queue_name) ON agent_runs FROM devasya_app;
REVOKE INSERT (queue_name) ON agent_runs FROM devasya_app;

DROP INDEX uq_workspaces_sample_owner;
ALTER TABLE workspaces DROP CONSTRAINT ck_workspaces_dismiss_only_sample;
ALTER TABLE workspaces DROP CONSTRAINT ck_workspaces_sample_not_personal;
ALTER TABLE workspaces DROP COLUMN sample_dismissed_at;
ALTER TABLE workspaces DROP COLUMN is_sample;

DROP INDEX ix_pages_workspace_recent;
ALTER TABLE pages DROP CONSTRAINT ck_pages_origin;
ALTER TABLE pages DROP COLUMN origin;

DROP INDEX ix_agent_runs_queue_active;
ALTER TABLE agent_runs DROP CONSTRAINT ck_agent_runs_queue_name;
ALTER TABLE agent_runs DROP COLUMN queue_name;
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
