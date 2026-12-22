"""M2 workspace core: users, workspaces, memberships, pages, page_documents, blocks,
outbox_events, outbox_event_receipts, with forced row level security.

Revision ID: 0002
Revises: 0001

Security model (details in docs/architecture/rls-and-tenant-isolation.md):

* Every table has ENABLE + FORCE ROW LEVEL SECURITY. Every policy names its role
  explicitly (never PUBLIC), so a policy written for one role can never apply to another.
* The user context is the M1 transaction-local setting ``app.user_id`` (set by
  ``devasya_api.db.rls.set_request_context`` with ``set_config(..., true)``). Missing
  context yields NULL, which matches no row.
* Membership checks go through ``app_security.member_role(workspace_id)``, a SECURITY
  DEFINER function owned by the NOLOGIN role ``devasya_authz``. That role reads
  ``memberships`` under its own ``USING (true)`` policy, so policies on ``memberships``
  can call the function without recursive policy evaluation, and no role needs BYPASSRLS.
* Privileges are granted explicitly per table and column. ``devasya_app`` gets no DELETE
  on pages (archive only), no UPDATE on ``workspace_id`` columns, no read of Yjs state,
  and INSERT-only access to the outbox.
* ``devasya_collab`` may read page/membership identifiers and read/update document state.
  ``devasya_worker`` may read and update outbox queue metadata and write receipts.
  Neither can read page titles, blocks or users.

Roles are provisioned by the platform (infra/docker/postgres/init/02-devasya-m2-roles.sh
locally), because the migration role has NOCREATEROLE.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from alembic import context, op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLES = (
    "outbox_event_receipts",
    "outbox_events",
    "blocks",
    "page_documents",
    "pages",
    "memberships",
    "workspaces",
    "users",
)

_REQUIRE_ROLES = """
DO $$
DECLARE
    missing text;
BEGIN
    SELECT string_agg(r, ', ') INTO missing
    FROM unnest(ARRAY['devasya_app', 'devasya_authz', 'devasya_worker', 'devasya_collab']) AS r
    WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r);
    IF missing IS NOT NULL THEN
        RAISE EXCEPTION 'Missing database roles: %. Provision them first (make db-provision, '
            'see infra/docker/postgres/init/02-devasya-m2-roles.sh).', missing;
    END IF;
END
$$;
"""

_SCHEMA_AND_FUNCTIONS = """
CREATE SCHEMA app_security;
REVOKE ALL ON SCHEMA app_security FROM PUBLIC;

-- Verified user id for the current transaction, or NULL when no context is set.
-- A malformed value raises invalid_text_representation (fail closed).
CREATE FUNCTION app_security.current_user_id() RETURNS uuid
    LANGUAGE sql STABLE PARALLEL SAFE
    SET search_path = ''
    AS $$ SELECT NULLIF(pg_catalog.current_setting('app.user_id', true), '')::uuid $$;

CREATE FUNCTION app_security.set_updated_at() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path = ''
    AS $$
BEGIN
    NEW.updated_at := pg_catalog.now();
    RETURN NEW;
END
$$;
"""

_TABLES_DDL = """
CREATE TABLE users (
    id uuid NOT NULL,
    email citext,
    display_name text,
    avatar_url text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    last_seen_at timestamptz,
    CONSTRAINT pk_users PRIMARY KEY (id),
    CONSTRAINT ck_users_email_length CHECK (email IS NULL OR length(email::text) <= 320),
    CONSTRAINT ck_users_display_name_length
        CHECK (display_name IS NULL OR length(display_name) <= 200),
    CONSTRAINT ck_users_avatar_url CHECK (
        avatar_url IS NULL OR (length(avatar_url) <= 2048 AND avatar_url ~ '^https://'))
);

CREATE TABLE workspaces (
    id uuid NOT NULL DEFAULT gen_random_uuid(),
    name text NOT NULL,
    slug text NOT NULL,
    owner_user_id uuid NOT NULL,
    is_personal boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_workspaces PRIMARY KEY (id),
    CONSTRAINT fk_workspaces_owner_user_id_users FOREIGN KEY (owner_user_id) REFERENCES users (id),
    CONSTRAINT uq_workspaces_slug UNIQUE (slug),
    CONSTRAINT ck_workspaces_name CHECK (length(btrim(name)) BETWEEN 1 AND 100),
    CONSTRAINT ck_workspaces_slug CHECK (slug ~ '^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$')
);
-- At most one personal workspace per user: the backstop for idempotent onboarding.
CREATE UNIQUE INDEX uq_workspaces_personal_owner ON workspaces (owner_user_id) WHERE is_personal;
CREATE INDEX ix_workspaces_owner_user_id ON workspaces (owner_user_id);

CREATE TABLE memberships (
    workspace_id uuid NOT NULL,
    user_id uuid NOT NULL,
    role text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_memberships PRIMARY KEY (workspace_id, user_id),
    CONSTRAINT fk_memberships_workspace_id_workspaces
        FOREIGN KEY (workspace_id) REFERENCES workspaces (id) ON DELETE CASCADE,
    CONSTRAINT fk_memberships_user_id_users FOREIGN KEY (user_id) REFERENCES users (id),
    CONSTRAINT ck_memberships_role CHECK (role IN ('owner', 'editor', 'viewer'))
);
CREATE INDEX ix_memberships_user_id ON memberships (user_id, workspace_id);

CREATE TABLE pages (
    id uuid NOT NULL DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL,
    parent_page_id uuid,
    title text NOT NULL DEFAULT '',
    icon text,
    position bigint NOT NULL DEFAULT 0,
    created_by uuid NOT NULL,
    archived_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_pages PRIMARY KEY (id),
    -- Target for composite foreign keys that pin children to the same workspace.
    CONSTRAINT uq_pages_workspace_id_id UNIQUE (workspace_id, id),
    CONSTRAINT fk_pages_workspace_id_workspaces
        FOREIGN KEY (workspace_id) REFERENCES workspaces (id) ON DELETE CASCADE,
    -- A parent must live in the same workspace (MATCH SIMPLE: NULL parent = root page).
    CONSTRAINT fk_pages_parent_same_workspace
        FOREIGN KEY (workspace_id, parent_page_id) REFERENCES pages (workspace_id, id),
    CONSTRAINT fk_pages_created_by_users FOREIGN KEY (created_by) REFERENCES users (id),
    CONSTRAINT ck_pages_not_own_parent CHECK (parent_page_id IS NULL OR parent_page_id <> id),
    CONSTRAINT ck_pages_title_length CHECK (length(title) <= 500),
    CONSTRAINT ck_pages_icon_length CHECK (icon IS NULL OR length(icon) BETWEEN 1 AND 64)
);
CREATE INDEX ix_pages_tree ON pages (workspace_id, parent_page_id, position, id)
    WHERE archived_at IS NULL;
CREATE INDEX ix_pages_parent ON pages (workspace_id, parent_page_id);

CREATE TABLE page_documents (
    id uuid NOT NULL DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL,
    page_id uuid NOT NULL,
    -- Native Yjs update (Y.encodeStateAsUpdate). NULL until the first store. Never JSON.
    yjs_state bytea,
    version bigint NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_page_documents PRIMARY KEY (id),
    CONSTRAINT uq_page_documents_page_id UNIQUE (page_id),
    CONSTRAINT fk_page_documents_page_same_workspace
        FOREIGN KEY (workspace_id, page_id) REFERENCES pages (workspace_id, id) ON DELETE CASCADE,
    CONSTRAINT ck_page_documents_version CHECK (version >= 0),
    -- Every Yjs v1 update starts with a varuint struct count; an empty doc is 2 bytes.
    -- 32 MiB ceiling guards against runaway documents.
    CONSTRAINT ck_page_documents_state_size
        CHECK (yjs_state IS NULL OR octet_length(yjs_state) BETWEEN 2 AND 33554432)
);
CREATE INDEX ix_page_documents_workspace_id ON page_documents (workspace_id);

CREATE TABLE blocks (
    id uuid NOT NULL,
    workspace_id uuid NOT NULL,
    page_id uuid NOT NULL,
    block_type text NOT NULL,
    parent_block_id uuid,
    properties jsonb NOT NULL DEFAULT '{}'::jsonb,
    position integer NOT NULL DEFAULT 0,
    source_revision bigint NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_blocks PRIMARY KEY (id),
    CONSTRAINT uq_blocks_workspace_id_page_id_id UNIQUE (workspace_id, page_id, id),
    CONSTRAINT fk_blocks_page_same_workspace
        FOREIGN KEY (workspace_id, page_id) REFERENCES pages (workspace_id, id) ON DELETE CASCADE,
    CONSTRAINT fk_blocks_parent_same_page
        FOREIGN KEY (workspace_id, page_id, parent_block_id)
        REFERENCES blocks (workspace_id, page_id, id) ON DELETE CASCADE,
    CONSTRAINT ck_blocks_block_type CHECK (block_type ~ '^[a-zA-Z][a-zA-Z0-9_-]{0,63}$'),
    CONSTRAINT ck_blocks_properties_object CHECK (jsonb_typeof(properties) = 'object'),
    CONSTRAINT ck_blocks_source_revision CHECK (source_revision >= 0)
);
CREATE INDEX ix_blocks_page ON blocks (workspace_id, page_id, parent_block_id, position);

CREATE TABLE outbox_events (
    id uuid NOT NULL DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL,
    actor_user_id uuid,
    aggregate_type text NOT NULL,
    aggregate_id uuid NOT NULL,
    event_type text NOT NULL,
    payload jsonb NOT NULL DEFAULT '{}'::jsonb,
    attempts integer NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now(),
    available_at timestamptz NOT NULL DEFAULT now(),
    claimed_at timestamptz,
    processed_at timestamptz,
    dead_lettered_at timestamptz,
    last_error text,
    CONSTRAINT pk_outbox_events PRIMARY KEY (id),
    CONSTRAINT fk_outbox_events_workspace_id_workspaces
        FOREIGN KEY (workspace_id) REFERENCES workspaces (id) ON DELETE CASCADE,
    CONSTRAINT fk_outbox_events_actor_user_id_users
        FOREIGN KEY (actor_user_id) REFERENCES users (id),
    CONSTRAINT ck_outbox_events_aggregate_type CHECK (aggregate_type IN ('workspace', 'page')),
    CONSTRAINT ck_outbox_events_event_type
        CHECK (event_type ~ '^[a-z][a-z_]*(\\.[a-z][a-z_]*)+$' AND length(event_type) <= 100),
    CONSTRAINT ck_outbox_events_payload_object CHECK (jsonb_typeof(payload) = 'object'),
    -- Payloads carry identifiers and metadata only, never document content.
    CONSTRAINT ck_outbox_events_payload_size CHECK (pg_column_size(payload) <= 8192),
    CONSTRAINT ck_outbox_events_attempts CHECK (attempts >= 0),
    CONSTRAINT ck_outbox_events_terminal_state
        CHECK (processed_at IS NULL OR dead_lettered_at IS NULL),
    CONSTRAINT ck_outbox_events_last_error_length
        CHECK (last_error IS NULL OR length(last_error) <= 1000)
);
CREATE INDEX ix_outbox_events_pending ON outbox_events (available_at, created_at)
    WHERE processed_at IS NULL AND dead_lettered_at IS NULL;
CREATE INDEX ix_outbox_events_workspace ON outbox_events (workspace_id, created_at);
CREATE INDEX ix_outbox_events_dead_lettered ON outbox_events (dead_lettered_at)
    WHERE dead_lettered_at IS NOT NULL;

-- Database-side idempotency markers: one row per (event, handler) that completed.
CREATE TABLE outbox_event_receipts (
    event_id uuid NOT NULL,
    handler text NOT NULL,
    processed_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_outbox_event_receipts PRIMARY KEY (event_id, handler),
    CONSTRAINT fk_outbox_event_receipts_event_id_outbox_events
        FOREIGN KEY (event_id) REFERENCES outbox_events (id) ON DELETE CASCADE,
    CONSTRAINT ck_outbox_event_receipts_handler CHECK (handler ~ '^[a-z][a-z0-9_.]{0,99}$')
);

CREATE TRIGGER trg_users_updated_at BEFORE UPDATE ON users
    FOR EACH ROW EXECUTE FUNCTION app_security.set_updated_at();
CREATE TRIGGER trg_workspaces_updated_at BEFORE UPDATE ON workspaces
    FOR EACH ROW EXECUTE FUNCTION app_security.set_updated_at();
CREATE TRIGGER trg_pages_updated_at BEFORE UPDATE ON pages
    FOR EACH ROW EXECUTE FUNCTION app_security.set_updated_at();
CREATE TRIGGER trg_page_documents_updated_at BEFORE UPDATE ON page_documents
    FOR EACH ROW EXECUTE FUNCTION app_security.set_updated_at();
CREATE TRIGGER trg_blocks_updated_at BEFORE UPDATE ON blocks
    FOR EACH ROW EXECUTE FUNCTION app_security.set_updated_at();
"""

_AUTHZ_FUNCTIONS = """
-- Role of the current user in a workspace, or NULL. SECURITY DEFINER as devasya_authz,
-- which can only read memberships (through its own policy). search_path is empty, so
-- every reference is schema-qualified and cannot be hijacked.
CREATE FUNCTION app_security.member_role(target_workspace_id uuid) RETURNS text
    LANGUAGE sql STABLE PARALLEL SAFE SECURITY DEFINER
    SET search_path = ''
    AS $$
        SELECT m.role FROM public.memberships AS m
        WHERE m.workspace_id = target_workspace_id
          AND m.user_id = app_security.current_user_id()
    $$;

GRANT CREATE ON SCHEMA app_security TO devasya_authz;
ALTER FUNCTION app_security.member_role(uuid) OWNER TO devasya_authz;
REVOKE CREATE ON SCHEMA app_security FROM devasya_authz;

-- Hierarchy guard: no cycles. Runs as the invoking role, under its RLS context. A
-- per-workspace advisory lock serialises concurrent re-parenting so two moves cannot
-- each pass the check and together form a cycle.
CREATE FUNCTION app_security.pages_guard_hierarchy() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path = ''
    AS $$
DECLARE
    found_cycle boolean;
BEGIN
    IF NEW.parent_page_id IS NULL THEN
        RETURN NEW;
    END IF;
    IF TG_OP = 'UPDATE' AND NEW.parent_page_id IS NOT DISTINCT FROM OLD.parent_page_id THEN
        RETURN NEW;
    END IF;
    PERFORM pg_catalog.pg_advisory_xact_lock(
        pg_catalog.hashtextextended('devasya.pages.tree:' || NEW.workspace_id::text, 0));
    WITH RECURSIVE ancestors(id, parent_page_id, depth) AS (
        SELECT p.id, p.parent_page_id, 1
        FROM public.pages AS p
        WHERE p.workspace_id = NEW.workspace_id AND p.id = NEW.parent_page_id
        UNION ALL
        SELECT p.id, p.parent_page_id, a.depth + 1
        FROM public.pages AS p
        JOIN ancestors AS a ON p.id = a.parent_page_id
        WHERE p.workspace_id = NEW.workspace_id AND a.depth < 1000
    )
    SELECT EXISTS (SELECT 1 FROM ancestors WHERE id = NEW.id) INTO found_cycle;
    IF found_cycle THEN
        RAISE EXCEPTION 'page hierarchy cycle'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'ck_pages_no_cycle';
    END IF;
    RETURN NEW;
END
$$;
CREATE TRIGGER trg_pages_guard_hierarchy
    BEFORE INSERT OR UPDATE OF parent_page_id ON pages
    FOR EACH ROW EXECUTE FUNCTION app_security.pages_guard_hierarchy();

-- The workspace owner's membership cannot be demoted or removed.
CREATE FUNCTION app_security.memberships_protect_owner() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path = ''
    AS $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM public.workspaces AS w
        WHERE w.id = OLD.workspace_id AND w.owner_user_id = OLD.user_id
    ) AND (TG_OP = 'DELETE' OR NEW.role <> 'owner') THEN
        RAISE EXCEPTION 'the workspace owner membership cannot be changed'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'ck_memberships_owner_protected';
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END
$$;
CREATE TRIGGER trg_memberships_protect_owner
    BEFORE UPDATE OR DELETE ON memberships
    FOR EACH ROW EXECUTE FUNCTION app_security.memberships_protect_owner();

REVOKE ALL ON ALL FUNCTIONS IN SCHEMA app_security FROM PUBLIC;
GRANT USAGE ON SCHEMA app_security TO devasya_app, devasya_authz;
GRANT EXECUTE ON FUNCTION app_security.current_user_id() TO devasya_app, devasya_authz;
GRANT EXECUTE ON FUNCTION app_security.member_role(uuid) TO devasya_app;
"""

_GRANTS = """
REVOKE ALL ON users, workspaces, memberships, pages, page_documents, blocks,
    outbox_events, outbox_event_receipts
    FROM PUBLIC, devasya_app, devasya_authz, devasya_worker, devasya_collab;

-- devasya_app: API request handling under the user's RLS context.
GRANT SELECT ON users TO devasya_app;
GRANT INSERT (id, email, display_name, avatar_url, last_seen_at) ON users TO devasya_app;
GRANT UPDATE (email, display_name, avatar_url, last_seen_at) ON users TO devasya_app;

GRANT SELECT ON workspaces TO devasya_app;
GRANT INSERT (id, name, slug, owner_user_id, is_personal) ON workspaces TO devasya_app;
GRANT UPDATE (name, slug) ON workspaces TO devasya_app;

GRANT SELECT, DELETE ON memberships TO devasya_app;
GRANT INSERT (workspace_id, user_id, role) ON memberships TO devasya_app;
GRANT UPDATE (role) ON memberships TO devasya_app;

GRANT SELECT ON pages TO devasya_app;
GRANT INSERT (id, workspace_id, parent_page_id, title, icon, position, created_by)
    ON pages TO devasya_app;
GRANT UPDATE (parent_page_id, title, icon, position, archived_at) ON pages TO devasya_app;

GRANT SELECT (id, workspace_id, page_id, version, created_at, updated_at)
    ON page_documents TO devasya_app;
GRANT INSERT (id, workspace_id, page_id) ON page_documents TO devasya_app;

GRANT SELECT, DELETE ON blocks TO devasya_app;
GRANT INSERT (id, workspace_id, page_id, block_type, parent_block_id, properties, position,
    source_revision) ON blocks TO devasya_app;
GRANT UPDATE (block_type, parent_block_id, properties, position, source_revision)
    ON blocks TO devasya_app;

GRANT INSERT (id, workspace_id, actor_user_id, aggregate_type, aggregate_id, event_type,
    payload) ON outbox_events TO devasya_app;

-- devasya_authz: reads memberships inside app_security.member_role only.
GRANT SELECT (workspace_id, user_id, role) ON memberships TO devasya_authz;

-- devasya_collab: authorisation lookups and Yjs state only.
GRANT SELECT (id, workspace_id, archived_at) ON pages TO devasya_collab;
GRANT SELECT (workspace_id, user_id, role) ON memberships TO devasya_collab;
GRANT SELECT (id, workspace_id, page_id, yjs_state, version, updated_at)
    ON page_documents TO devasya_collab;
GRANT UPDATE (yjs_state, version) ON page_documents TO devasya_collab;

-- devasya_worker: outbox queue metadata and idempotency receipts only.
GRANT SELECT ON outbox_events TO devasya_worker;
GRANT UPDATE (attempts, available_at, claimed_at, processed_at, dead_lettered_at, last_error)
    ON outbox_events TO devasya_worker;
GRANT SELECT, INSERT ON outbox_event_receipts TO devasya_worker;
"""

_RLS = """
ALTER TABLE users ENABLE ROW LEVEL SECURITY;
ALTER TABLE users FORCE ROW LEVEL SECURITY;
ALTER TABLE workspaces ENABLE ROW LEVEL SECURITY;
ALTER TABLE workspaces FORCE ROW LEVEL SECURITY;
ALTER TABLE memberships ENABLE ROW LEVEL SECURITY;
ALTER TABLE memberships FORCE ROW LEVEL SECURITY;
ALTER TABLE pages ENABLE ROW LEVEL SECURITY;
ALTER TABLE pages FORCE ROW LEVEL SECURITY;
ALTER TABLE page_documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE page_documents FORCE ROW LEVEL SECURITY;
ALTER TABLE blocks ENABLE ROW LEVEL SECURITY;
ALTER TABLE blocks FORCE ROW LEVEL SECURITY;
ALTER TABLE outbox_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE outbox_events FORCE ROW LEVEL SECURITY;
ALTER TABLE outbox_event_receipts ENABLE ROW LEVEL SECURITY;
ALTER TABLE outbox_event_receipts FORCE ROW LEVEL SECURITY;

-- users: a user sees and edits only their own profile row.
CREATE POLICY users_self_select ON users FOR SELECT TO devasya_app
    USING (id = app_security.current_user_id());
CREATE POLICY users_self_insert ON users FOR INSERT TO devasya_app
    WITH CHECK (id = app_security.current_user_id());
CREATE POLICY users_self_update ON users FOR UPDATE TO devasya_app
    USING (id = app_security.current_user_id())
    WITH CHECK (id = app_security.current_user_id());

-- workspaces: members read; anyone creates a workspace they own; owners rename.
CREATE POLICY workspaces_member_select ON workspaces FOR SELECT TO devasya_app
    USING (owner_user_id = app_security.current_user_id()
           OR app_security.member_role(id) IS NOT NULL);
CREATE POLICY workspaces_owner_insert ON workspaces FOR INSERT TO devasya_app
    WITH CHECK (owner_user_id = app_security.current_user_id());
CREATE POLICY workspaces_owner_update ON workspaces FOR UPDATE TO devasya_app
    USING (app_security.member_role(id) = 'owner')
    WITH CHECK (app_security.member_role(id) = 'owner');

-- memberships: own rows and co-members are visible; only owners change roles. The
-- bootstrap insert lets a workspace's owner_user_id add themselves as owner.
CREATE POLICY memberships_member_select ON memberships FOR SELECT TO devasya_app
    USING (user_id = app_security.current_user_id()
           OR app_security.member_role(workspace_id) IS NOT NULL);
CREATE POLICY memberships_insert ON memberships FOR INSERT TO devasya_app
    WITH CHECK (
        app_security.member_role(workspace_id) = 'owner'
        OR (user_id = app_security.current_user_id()
            AND role = 'owner'
            AND EXISTS (SELECT 1 FROM workspaces AS w
                        WHERE w.id = workspace_id
                          AND w.owner_user_id = app_security.current_user_id())));
CREATE POLICY memberships_owner_update ON memberships FOR UPDATE TO devasya_app
    USING (app_security.member_role(workspace_id) = 'owner')
    WITH CHECK (app_security.member_role(workspace_id) = 'owner');
CREATE POLICY memberships_owner_delete ON memberships FOR DELETE TO devasya_app
    USING (app_security.member_role(workspace_id) = 'owner');
CREATE POLICY memberships_authz_select ON memberships FOR SELECT TO devasya_authz
    USING (true);
CREATE POLICY memberships_collab_select ON memberships FOR SELECT TO devasya_collab
    USING (true);

-- pages: members read; owners and editors write. No DELETE privilege exists.
CREATE POLICY pages_member_select ON pages FOR SELECT TO devasya_app
    USING (app_security.member_role(workspace_id) IS NOT NULL);
CREATE POLICY pages_editor_insert ON pages FOR INSERT TO devasya_app
    WITH CHECK (app_security.member_role(workspace_id) IN ('owner', 'editor')
                AND created_by = app_security.current_user_id());
CREATE POLICY pages_editor_update ON pages FOR UPDATE TO devasya_app
    USING (app_security.member_role(workspace_id) IN ('owner', 'editor'))
    WITH CHECK (app_security.member_role(workspace_id) IN ('owner', 'editor'));
CREATE POLICY pages_collab_select ON pages FOR SELECT TO devasya_collab
    USING (true);

-- page_documents: members read metadata; editors create the row with the page; the
-- collab service reads and updates Yjs state.
CREATE POLICY page_documents_member_select ON page_documents FOR SELECT TO devasya_app
    USING (app_security.member_role(workspace_id) IS NOT NULL);
CREATE POLICY page_documents_editor_insert ON page_documents FOR INSERT TO devasya_app
    WITH CHECK (app_security.member_role(workspace_id) IN ('owner', 'editor'));
CREATE POLICY page_documents_collab_select ON page_documents FOR SELECT TO devasya_collab
    USING (true);
CREATE POLICY page_documents_collab_update ON page_documents FOR UPDATE TO devasya_collab
    USING (true) WITH CHECK (true);

-- blocks: members read; owners and editors write.
CREATE POLICY blocks_member_select ON blocks FOR SELECT TO devasya_app
    USING (app_security.member_role(workspace_id) IS NOT NULL);
CREATE POLICY blocks_editor_insert ON blocks FOR INSERT TO devasya_app
    WITH CHECK (app_security.member_role(workspace_id) IN ('owner', 'editor'));
CREATE POLICY blocks_editor_update ON blocks FOR UPDATE TO devasya_app
    USING (app_security.member_role(workspace_id) IN ('owner', 'editor'))
    WITH CHECK (app_security.member_role(workspace_id) IN ('owner', 'editor'));
CREATE POLICY blocks_editor_delete ON blocks FOR DELETE TO devasya_app
    USING (app_security.member_role(workspace_id) IN ('owner', 'editor'));

-- outbox_events: the API appends events for its own mutations and cannot read them back;
-- the worker reads and updates queue state.
CREATE POLICY outbox_events_actor_insert ON outbox_events FOR INSERT TO devasya_app
    WITH CHECK (actor_user_id = app_security.current_user_id()
                AND app_security.member_role(workspace_id) IN ('owner', 'editor'));
CREATE POLICY outbox_events_worker_select ON outbox_events FOR SELECT TO devasya_worker
    USING (true);
CREATE POLICY outbox_events_worker_update ON outbox_events FOR UPDATE TO devasya_worker
    USING (true) WITH CHECK (true);

CREATE POLICY outbox_event_receipts_worker_select ON outbox_event_receipts
    FOR SELECT TO devasya_worker USING (true);
CREATE POLICY outbox_event_receipts_worker_insert ON outbox_event_receipts
    FOR INSERT TO devasya_worker WITH CHECK (true);
"""


def _execute_script(sql: str) -> None:
    """Run a multi-statement script inside the migration transaction.

    asyncpg prepares every SQLAlchemy statement, and a prepared statement may hold only
    one command, so the script goes through the driver's simple-query ``execute`` on the
    same connection (and therefore the same transaction).
    """
    if context.is_offline_mode():
        op.execute(sql)
        return
    dbapi_connection: Any = op.get_bind().connection.dbapi_connection
    dbapi_connection.run_async(lambda driver: driver.execute(sql))


def upgrade() -> None:
    for script in (_REQUIRE_ROLES, _SCHEMA_AND_FUNCTIONS, _TABLES_DDL, _AUTHZ_FUNCTIONS):
        _execute_script(script)
    _execute_script(_GRANTS)
    _execute_script(_RLS)


def downgrade() -> None:
    for table in _TABLES:
        op.execute(f"DROP TABLE IF EXISTS {table}")
    # The schema owner (migrator) may drop the schema with its contents, including
    # member_role, which is owned by devasya_authz.
    op.execute("DROP SCHEMA IF EXISTS app_security CASCADE")
