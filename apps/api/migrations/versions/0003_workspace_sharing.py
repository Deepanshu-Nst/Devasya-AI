"""M2.1 workspace sharing: invitations, member management guards and access-change
notifications for live collaboration revocation.

Revision ID: 0003
Revises: 0002

* ``workspace_invitations`` stores only a SHA-256 hash of the one-time token. The API role
  can never read ``token_hash``.
* Invitees are not members, so they cannot see invitations through RLS. Preview and
  acceptance go through two SECURITY DEFINER functions owned by the NOLOGIN role
  ``devasya_invites``, which holds only the privileges those functions need.
* Owners may set member roles to editor/viewer only (no owner promotion through the API
  role), and a workspace can never lose its last owner.
* Membership role changes/removals and page archival raise ``pg_notify('devasya_access',
  ...)`` from row triggers. NOTIFY is transactional: listeners hear it only after commit.
  Payloads carry identifiers only.
* Co-members may read each other's profile rows (display data) through
  ``app_security.shares_workspace``; e-mail addresses are returned to owners only by the
  service layer.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from alembic import context, op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_REQUIRE_ROLES = """
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'devasya_invites') THEN
        RAISE EXCEPTION 'Missing database role devasya_invites. Provision it first '
            '(make db-provision, see infra/docker/postgres/init/02-devasya-m2-roles.sh).';
    END IF;
END
$$;
"""

_UPGRADE = r"""
CREATE TABLE workspace_invitations (
    id uuid NOT NULL DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL,
    email citext NOT NULL,
    role text NOT NULL,
    token_hash bytea NOT NULL,
    invited_by uuid NOT NULL,
    expires_at timestamptz NOT NULL,
    accepted_at timestamptz,
    accepted_by uuid,
    revoked_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_workspace_invitations PRIMARY KEY (id),
    CONSTRAINT fk_workspace_invitations_workspace_id_workspaces
        FOREIGN KEY (workspace_id) REFERENCES workspaces (id) ON DELETE CASCADE,
    CONSTRAINT fk_workspace_invitations_invited_by_users
        FOREIGN KEY (invited_by) REFERENCES users (id),
    CONSTRAINT fk_workspace_invitations_accepted_by_users
        FOREIGN KEY (accepted_by) REFERENCES users (id),
    CONSTRAINT uq_workspace_invitations_token_hash UNIQUE (token_hash),
    CONSTRAINT ck_workspace_invitations_role CHECK (role IN ('editor', 'viewer')),
    CONSTRAINT ck_workspace_invitations_token_hash CHECK (octet_length(token_hash) = 32),
    CONSTRAINT ck_workspace_invitations_email CHECK (
        length(email::text) BETWEEN 3 AND 320 AND email::text = lower(btrim(email::text))
        AND email::text ~ '^[^@\s]+@[^@\s]+$'),
    CONSTRAINT ck_workspace_invitations_expiry CHECK (expires_at > created_at),
    CONSTRAINT ck_workspace_invitations_accepted
        CHECK ((accepted_at IS NULL) = (accepted_by IS NULL)),
    CONSTRAINT ck_workspace_invitations_terminal
        CHECK (accepted_at IS NULL OR revoked_at IS NULL)
);
-- One open invitation per (workspace, e-mail); re-inviting revokes the previous link.
CREATE UNIQUE INDEX uq_workspace_invitations_open
    ON workspace_invitations (workspace_id, email)
    WHERE accepted_at IS NULL AND revoked_at IS NULL;
CREATE INDEX ix_workspace_invitations_workspace
    ON workspace_invitations (workspace_id, created_at);

-- ----------------------------------------------------------------- helper functions
-- True when the current user and target_user_id share at least one workspace.
CREATE FUNCTION app_security.shares_workspace(target_user_id uuid) RETURNS boolean
    LANGUAGE sql STABLE PARALLEL SAFE SECURITY DEFINER
    SET search_path = ''
    AS $$
        SELECT EXISTS (
            SELECT 1
            FROM public.memberships AS mine
            JOIN public.memberships AS theirs ON theirs.workspace_id = mine.workspace_id
            WHERE mine.user_id = app_security.current_user_id()
              AND theirs.user_id = target_user_id)
    $$;

-- Invitation preview by token hash: what the holder of a valid link may see.
CREATE FUNCTION app_security.preview_invitation(p_token_hash bytea)
    RETURNS TABLE (workspace_id uuid, workspace_name text, role text, expires_at timestamptz,
                   status text)
    LANGUAGE plpgsql STABLE SECURITY DEFINER
    SET search_path = ''
    AS $$
DECLARE
    inv record;
BEGIN
    IF app_security.current_user_id() IS NULL THEN
        RAISE EXCEPTION 'no user context' USING ERRCODE = 'insufficient_privilege';
    END IF;
    SELECT i.workspace_id, i.role, i.expires_at, i.accepted_at, i.revoked_at, w.name
      INTO inv
      FROM public.workspace_invitations AS i
      JOIN public.workspaces AS w ON w.id = i.workspace_id
     WHERE i.token_hash = p_token_hash;
    IF NOT FOUND THEN
        RETURN QUERY SELECT NULL::uuid, NULL::text, NULL::text, NULL::timestamptz,
                            'invalid'::text;
        RETURN;
    END IF;
    RETURN QUERY SELECT inv.workspace_id, inv.name, inv.role, inv.expires_at,
        CASE
            WHEN inv.revoked_at IS NOT NULL THEN 'revoked'
            WHEN inv.accepted_at IS NOT NULL THEN 'accepted'
            WHEN inv.expires_at <= pg_catalog.now() THEN 'expired'
            ELSE 'pending'
        END;
END
$$;

-- Atomic, exactly-once acceptance. p_verified_email must come from a trusted
-- verification of the caller's identity (the API checks Supabase Auth), never from a
-- request body. The membership row is created for app_security.current_user_id() only.
CREATE FUNCTION app_security.accept_invitation(p_token_hash bytea, p_verified_email text)
    RETURNS TABLE (status text, workspace_id uuid, role text)
    LANGUAGE plpgsql VOLATILE SECURITY DEFINER
    SET search_path = ''
    AS $$
DECLARE
    uid uuid := app_security.current_user_id();
    inv record;
    existing text;
BEGIN
    IF uid IS NULL THEN
        RAISE EXCEPTION 'no user context' USING ERRCODE = 'insufficient_privilege';
    END IF;
    SELECT i.id, i.workspace_id, i.email::text AS email, i.role, i.expires_at,
           i.accepted_at, i.accepted_by, i.revoked_at
      INTO inv
      FROM public.workspace_invitations AS i
     WHERE i.token_hash = p_token_hash
       FOR UPDATE;
    IF NOT FOUND THEN
        RETURN QUERY SELECT 'invalid'::text, NULL::uuid, NULL::text;
        RETURN;
    END IF;
    IF inv.revoked_at IS NOT NULL THEN
        RETURN QUERY SELECT 'revoked'::text, NULL::uuid, NULL::text;
        RETURN;
    END IF;
    IF inv.accepted_at IS NOT NULL THEN
        IF inv.accepted_by = uid THEN
            RETURN QUERY SELECT 'already_accepted'::text, inv.workspace_id, inv.role;
        ELSE
            RETURN QUERY SELECT 'invalid'::text, NULL::uuid, NULL::text;
        END IF;
        RETURN;
    END IF;
    IF inv.expires_at <= pg_catalog.now() THEN
        RETURN QUERY SELECT 'expired'::text, NULL::uuid, NULL::text;
        RETURN;
    END IF;
    IF p_verified_email IS NULL
       OR pg_catalog.lower(pg_catalog.btrim(p_verified_email)) <> inv.email THEN
        RETURN QUERY SELECT 'email_mismatch'::text, NULL::uuid, NULL::text;
        RETURN;
    END IF;
    SELECT m.role INTO existing FROM public.memberships AS m
     WHERE m.workspace_id = inv.workspace_id AND m.user_id = uid;
    IF existing IS NULL THEN
        INSERT INTO public.memberships (workspace_id, user_id, role)
        VALUES (inv.workspace_id, uid, inv.role);
    END IF;
    UPDATE public.workspace_invitations AS i
       SET accepted_at = pg_catalog.now(), accepted_by = uid
     WHERE i.id = inv.id;
    IF existing IS NULL THEN
        RETURN QUERY SELECT 'accepted'::text, inv.workspace_id, inv.role;
    ELSE
        RETURN QUERY SELECT 'already_member'::text, inv.workspace_id, existing;
    END IF;
END
$$;

-- A workspace must always keep at least one owner.
CREATE FUNCTION app_security.memberships_keep_last_owner() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path = ''
    AS $$
BEGIN
    IF OLD.role = 'owner' AND (TG_OP = 'DELETE' OR NEW.role <> 'owner') THEN
        PERFORM pg_catalog.pg_advisory_xact_lock(
            pg_catalog.hashtextextended(
                'devasya.memberships.owners:' || OLD.workspace_id::text, 0));
        IF NOT EXISTS (
            SELECT 1 FROM public.memberships AS m
            WHERE m.workspace_id = OLD.workspace_id AND m.role = 'owner'
              AND m.user_id <> OLD.user_id
        ) AND EXISTS (SELECT 1 FROM public.workspaces AS w WHERE w.id = OLD.workspace_id) THEN
            RAISE EXCEPTION 'a workspace must keep at least one owner'
                USING ERRCODE = 'check_violation', CONSTRAINT = 'ck_memberships_last_owner';
        END IF;
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END
$$;
CREATE TRIGGER trg_memberships_keep_last_owner
    BEFORE UPDATE OR DELETE ON memberships
    FOR EACH ROW EXECUTE FUNCTION app_security.memberships_keep_last_owner();

-- Access-change notifications (delivered at commit; identifiers only).
CREATE FUNCTION app_security.notify_membership_change() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path = ''
    AS $$
BEGIN
    PERFORM pg_catalog.pg_notify('devasya_access', pg_catalog.json_build_object(
        'type', 'membership',
        'op', pg_catalog.lower(TG_OP),
        'workspace_id', OLD.workspace_id,
        'user_id', OLD.user_id)::text);
    RETURN NULL;
END
$$;
CREATE TRIGGER trg_memberships_notify_update
    AFTER UPDATE OF role ON memberships
    FOR EACH ROW WHEN (OLD.role IS DISTINCT FROM NEW.role)
    EXECUTE FUNCTION app_security.notify_membership_change();
CREATE TRIGGER trg_memberships_notify_delete
    AFTER DELETE ON memberships
    FOR EACH ROW EXECUTE FUNCTION app_security.notify_membership_change();

CREATE FUNCTION app_security.notify_page_archived() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path = ''
    AS $$
BEGIN
    PERFORM pg_catalog.pg_notify('devasya_access', pg_catalog.json_build_object(
        'type', 'page',
        'op', 'archived',
        'workspace_id', NEW.workspace_id,
        'page_id', NEW.id)::text);
    RETURN NULL;
END
$$;
CREATE TRIGGER trg_pages_notify_archived
    AFTER UPDATE OF archived_at ON pages
    FOR EACH ROW WHEN (OLD.archived_at IS NULL AND NEW.archived_at IS NOT NULL)
    EXECUTE FUNCTION app_security.notify_page_archived();

-- Ownership hand-off for the SECURITY DEFINER functions.
GRANT CREATE ON SCHEMA app_security TO devasya_authz, devasya_invites;
ALTER FUNCTION app_security.shares_workspace(uuid) OWNER TO devasya_authz;
ALTER FUNCTION app_security.preview_invitation(bytea) OWNER TO devasya_invites;
ALTER FUNCTION app_security.accept_invitation(bytea, text) OWNER TO devasya_invites;
REVOKE CREATE ON SCHEMA app_security FROM devasya_authz, devasya_invites;

REVOKE ALL ON FUNCTION app_security.shares_workspace(uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION app_security.preview_invitation(bytea) FROM PUBLIC;
REVOKE ALL ON FUNCTION app_security.accept_invitation(bytea, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION app_security.memberships_keep_last_owner() FROM PUBLIC;
REVOKE ALL ON FUNCTION app_security.notify_membership_change() FROM PUBLIC;
REVOKE ALL ON FUNCTION app_security.notify_page_archived() FROM PUBLIC;
GRANT USAGE ON SCHEMA app_security TO devasya_invites;
GRANT EXECUTE ON FUNCTION app_security.current_user_id() TO devasya_invites;
GRANT EXECUTE ON FUNCTION app_security.shares_workspace(uuid) TO devasya_app;
GRANT EXECUTE ON FUNCTION app_security.preview_invitation(bytea) TO devasya_app;
GRANT EXECUTE ON FUNCTION app_security.accept_invitation(bytea, text) TO devasya_app;

-- ----------------------------------------------------------------- privileges
REVOKE ALL ON workspace_invitations
    FROM PUBLIC, devasya_app, devasya_authz, devasya_invites, devasya_worker, devasya_collab;
-- The API role never reads token_hash.
GRANT SELECT (id, workspace_id, email, role, invited_by, expires_at, accepted_at,
    accepted_by, revoked_at, created_at) ON workspace_invitations TO devasya_app;
GRANT INSERT (id, workspace_id, email, role, token_hash, invited_by, expires_at)
    ON workspace_invitations TO devasya_app;
GRANT UPDATE (revoked_at) ON workspace_invitations TO devasya_app;

GRANT SELECT (id, workspace_id, email, role, token_hash, expires_at, accepted_at,
    accepted_by, revoked_at) ON workspace_invitations TO devasya_invites;
GRANT UPDATE (accepted_at, accepted_by) ON workspace_invitations TO devasya_invites;
GRANT SELECT (id, name) ON workspaces TO devasya_invites;
GRANT SELECT (workspace_id, user_id, role) ON memberships TO devasya_invites;
GRANT INSERT (workspace_id, user_id, role) ON memberships TO devasya_invites;

-- ----------------------------------------------------------------- RLS
ALTER TABLE workspace_invitations ENABLE ROW LEVEL SECURITY;
ALTER TABLE workspace_invitations FORCE ROW LEVEL SECURITY;

CREATE POLICY workspace_invitations_owner_select ON workspace_invitations
    FOR SELECT TO devasya_app
    USING (app_security.member_role(workspace_id) = 'owner');
CREATE POLICY workspace_invitations_owner_insert ON workspace_invitations
    FOR INSERT TO devasya_app
    WITH CHECK (app_security.member_role(workspace_id) = 'owner'
                AND invited_by = app_security.current_user_id()
                AND role IN ('editor', 'viewer')
                AND expires_at > now()
                AND expires_at <= now() + interval '30 days');
CREATE POLICY workspace_invitations_owner_update ON workspace_invitations
    FOR UPDATE TO devasya_app
    USING (app_security.member_role(workspace_id) = 'owner')
    WITH CHECK (app_security.member_role(workspace_id) = 'owner');

CREATE POLICY workspace_invitations_invites_select ON workspace_invitations
    FOR SELECT TO devasya_invites USING (true);
CREATE POLICY workspace_invitations_invites_update ON workspace_invitations
    FOR UPDATE TO devasya_invites USING (true) WITH CHECK (true);
CREATE POLICY workspaces_invites_select ON workspaces
    FOR SELECT TO devasya_invites USING (true);
CREATE POLICY memberships_invites_select ON memberships
    FOR SELECT TO devasya_invites USING (true);
-- Acceptance inserts the caller's own membership with the invited (non-owner) role.
CREATE POLICY memberships_invites_insert ON memberships
    FOR INSERT TO devasya_invites
    WITH CHECK (user_id = app_security.current_user_id() AND role IN ('editor', 'viewer'));

-- Owners may only assign editor/viewer. Owner promotion is not possible through the API role.
DROP POLICY memberships_owner_update ON memberships;
CREATE POLICY memberships_owner_update ON memberships FOR UPDATE TO devasya_app
    USING (app_security.member_role(workspace_id) = 'owner')
    WITH CHECK (app_security.member_role(workspace_id) = 'owner'
                AND role IN ('editor', 'viewer'));
DROP POLICY memberships_insert ON memberships;
CREATE POLICY memberships_insert ON memberships FOR INSERT TO devasya_app
    WITH CHECK (
        (app_security.member_role(workspace_id) = 'owner' AND role IN ('editor', 'viewer'))
        OR (user_id = app_security.current_user_id()
            AND role = 'owner'
            AND EXISTS (SELECT 1 FROM workspaces AS w
                        WHERE w.id = workspace_id
                          AND w.owner_user_id = app_security.current_user_id())));

-- Co-members see each other's profile rows (display data).
CREATE POLICY users_comember_select ON users FOR SELECT TO devasya_app
    USING (app_security.shares_workspace(id));
"""

_DOWNGRADE = """
DROP POLICY IF EXISTS users_comember_select ON users;
DROP POLICY IF EXISTS memberships_invites_insert ON memberships;
DROP POLICY IF EXISTS memberships_invites_select ON memberships;
DROP POLICY IF EXISTS workspaces_invites_select ON workspaces;

DROP POLICY memberships_owner_update ON memberships;
CREATE POLICY memberships_owner_update ON memberships FOR UPDATE TO devasya_app
    USING (app_security.member_role(workspace_id) = 'owner')
    WITH CHECK (app_security.member_role(workspace_id) = 'owner');
DROP POLICY memberships_insert ON memberships;
CREATE POLICY memberships_insert ON memberships FOR INSERT TO devasya_app
    WITH CHECK (
        app_security.member_role(workspace_id) = 'owner'
        OR (user_id = app_security.current_user_id()
            AND role = 'owner'
            AND EXISTS (SELECT 1 FROM workspaces AS w
                        WHERE w.id = workspace_id
                          AND w.owner_user_id = app_security.current_user_id())));

REVOKE ALL ON workspaces FROM devasya_invites;
REVOKE ALL ON memberships FROM devasya_invites;

DROP TRIGGER IF EXISTS trg_pages_notify_archived ON pages;
DROP TRIGGER IF EXISTS trg_memberships_notify_delete ON memberships;
DROP TRIGGER IF EXISTS trg_memberships_notify_update ON memberships;
DROP TRIGGER IF EXISTS trg_memberships_keep_last_owner ON memberships;
DROP TABLE IF EXISTS workspace_invitations;
DROP FUNCTION IF EXISTS app_security.notify_page_archived();
DROP FUNCTION IF EXISTS app_security.notify_membership_change();
DROP FUNCTION IF EXISTS app_security.memberships_keep_last_owner();
DROP FUNCTION IF EXISTS app_security.accept_invitation(bytea, text);
DROP FUNCTION IF EXISTS app_security.preview_invitation(bytea);
DROP FUNCTION IF EXISTS app_security.shares_workspace(uuid);
REVOKE ALL ON SCHEMA app_security FROM devasya_invites;
"""


def _execute_script(sql: str) -> None:
    """Run a multi-statement script on the migration connection (see 0002)."""
    if context.is_offline_mode():
        op.execute(sql)
        return
    dbapi_connection: Any = op.get_bind().connection.dbapi_connection
    dbapi_connection.run_async(lambda driver: driver.execute(sql))


def upgrade() -> None:
    _execute_script(_REQUIRE_ROLES)
    _execute_script(_UPGRADE)


def downgrade() -> None:
    _execute_script(_DOWNGRADE)
