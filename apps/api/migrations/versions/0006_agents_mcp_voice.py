"""M4 agents, changesets and MCP; M5 voice sessions.

Revision ID: 0006
Revises: 0005

Contract: docs/architecture/m4-m5-integration-contract.md.

Ownership and privileges:

* ``agent_runs`` are created by ``devasya_app`` for the verified caller and are private to
  that user (and only while a member). Lifecycle columns (status, lease, plan, summary,
  usage) are written by the agent worker as ``devasya_worker``, the system role that also
  claims queued runs. Tool calls inside a run execute as ``devasya_app`` with
  ``app.user_id`` set to the run's user, so RLS enforces the initiating user's permissions.
* ``agent_run_events`` (user-visible progress) are appended by the worker only.
* ``tool_invocations`` is the shared audit log for agent tool calls, Devasya MCP server
  calls and external MCP client calls. Arguments are sanitized summaries, never secrets.
* ``changesets`` / ``changeset_events``: AI proposals and their audit trail. Private to the
  user on whose behalf they were proposed (``actor_user_id``). Creating, approving and
  applying require an editor or owner role at that moment. Document content is never
  written here: approved operations are applied by the collab document service.
* ``mcp_access_tokens``: personal, workspace-scoped bearer tokens for the Devasya MCP
  server. Only a SHA-256 hash is stored; the API role can never read ``token_hash``.
  Resolution goes through ``app_security.resolve_mcp_token`` (SECURITY DEFINER, owned by
  ``devasya_authz``).
* ``mcp_connections`` / ``mcp_connection_secrets`` / ``mcp_tools``: external MCP servers.
  Owners manage them; members can see them. Secrets are stored encrypted (application-side
  AES-GCM/Fernet with ``MCP_ENCRYPTION_KEY``); the database only ever holds ciphertext.
  Discovered tools start ``disabled``.
* ``voice_sessions``: session metadata and latency metrics only. Raw audio is never stored.
* ``agent_checkpoint`` schema: LangGraph ``AsyncPostgresSaver`` tables (static copy of the
  langgraph-checkpoint-postgres 3.3 migrations, recorded in ``checkpoint_migrations`` so the
  saver's ``setup()`` is never needed at runtime). Only ``devasya_worker`` can use it.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from alembic import context, op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Number of entries in langgraph.checkpoint.postgres.base.MIGRATIONS this schema matches.
# The agent worker refuses to start when the installed library expects a newer schema.
CHECKPOINT_SCHEMA_VERSIONS = 10

_UPGRADE = r"""
-- ================================================================= agent runs
CREATE TABLE agent_runs (
    id uuid NOT NULL DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL,
    user_id uuid NOT NULL,
    conversation_id uuid,
    source text NOT NULL DEFAULT 'web',
    request text NOT NULL,
    idempotency_key text,
    status text NOT NULL DEFAULT 'queued',
    current_step text,
    plan jsonb NOT NULL DEFAULT '[]'::jsonb,
    summary text,
    result jsonb NOT NULL DEFAULT '{}'::jsonb,
    limits jsonb NOT NULL DEFAULT '{}'::jsonb,
    usage jsonb NOT NULL DEFAULT '{}'::jsonb,
    error_code text,
    attempts integer NOT NULL DEFAULT 0,
    thread_id text NOT NULL,
    checkpoint_id text,
    lease_owner text,
    lease_expires_at timestamptz,
    cancel_requested_at timestamptz,
    resume_requested_at timestamptz,
    deadline_at timestamptz,
    started_at timestamptz,
    waiting_since timestamptz,
    completed_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_agent_runs PRIMARY KEY (id),
    CONSTRAINT uq_agent_runs_workspace_id_id UNIQUE (workspace_id, id),
    CONSTRAINT uq_agent_runs_thread_id UNIQUE (thread_id),
    CONSTRAINT fk_agent_runs_workspace_id_workspaces
        FOREIGN KEY (workspace_id) REFERENCES workspaces (id) ON DELETE CASCADE,
    CONSTRAINT fk_agent_runs_user_id_users FOREIGN KEY (user_id) REFERENCES users (id),
    CONSTRAINT fk_agent_runs_conversation_same_workspace
        FOREIGN KEY (workspace_id, conversation_id)
        REFERENCES conversations (workspace_id, id) ON DELETE SET NULL (conversation_id),
    CONSTRAINT ck_agent_runs_status CHECK (status IN
        ('queued', 'planning', 'running', 'waiting_approval', 'completed', 'failed',
         'cancelled')),
    CONSTRAINT ck_agent_runs_source CHECK (source IN ('web', 'voice', 'mcp')),
    CONSTRAINT ck_agent_runs_request_length CHECK (length(request) BETWEEN 1 AND 4000),
    CONSTRAINT ck_agent_runs_idempotency_key
        CHECK (idempotency_key IS NULL OR idempotency_key ~ '^[A-Za-z0-9._:-]{8,128}$'),
    CONSTRAINT ck_agent_runs_summary_length CHECK (summary IS NULL OR length(summary) <= 8000),
    CONSTRAINT ck_agent_runs_current_step
        CHECK (current_step IS NULL OR length(current_step) <= 200),
    CONSTRAINT ck_agent_runs_error_code
        CHECK (error_code IS NULL OR error_code ~ '^[a-z][a-z0-9_]{0,63}$'),
    CONSTRAINT ck_agent_runs_attempts CHECK (attempts >= 0),
    CONSTRAINT ck_agent_runs_json CHECK (
        jsonb_typeof(plan) = 'array' AND pg_column_size(plan) <= 32768
        AND jsonb_typeof(result) = 'object' AND pg_column_size(result) <= 65536
        AND jsonb_typeof(limits) = 'object' AND pg_column_size(limits) <= 4096
        AND jsonb_typeof(usage) = 'object' AND pg_column_size(usage) <= 4096)
);
-- One run per idempotency key per user and workspace (duplicate submits return it).
CREATE UNIQUE INDEX uq_agent_runs_idempotency
    ON agent_runs (workspace_id, user_id, idempotency_key) WHERE idempotency_key IS NOT NULL;
CREATE INDEX ix_agent_runs_owner ON agent_runs (workspace_id, user_id, created_at DESC, id DESC);
CREATE INDEX ix_agent_runs_claimable ON agent_runs (status, lease_expires_at)
    WHERE status IN ('queued', 'planning', 'running');

CREATE TABLE agent_run_events (
    id bigint GENERATED ALWAYS AS IDENTITY,
    run_id uuid NOT NULL,
    workspace_id uuid NOT NULL,
    user_id uuid NOT NULL,
    seq integer NOT NULL,
    type text NOT NULL,
    payload jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_agent_run_events PRIMARY KEY (id),
    CONSTRAINT uq_agent_run_events_run_seq UNIQUE (run_id, seq),
    CONSTRAINT fk_agent_run_events_run_same_workspace
        FOREIGN KEY (workspace_id, run_id) REFERENCES agent_runs (workspace_id, id)
        ON DELETE CASCADE,
    CONSTRAINT ck_agent_run_events_type CHECK (type ~ '^[a-z][a-z0-9_.]{0,63}$'),
    CONSTRAINT ck_agent_run_events_seq CHECK (seq >= 1),
    CONSTRAINT ck_agent_run_events_payload
        CHECK (jsonb_typeof(payload) = 'object' AND pg_column_size(payload) <= 16384)
);

-- ================================================================= MCP access tokens
CREATE TABLE mcp_access_tokens (
    id uuid NOT NULL DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL,
    user_id uuid NOT NULL,
    name text NOT NULL,
    token_hash bytea NOT NULL,
    token_prefix text NOT NULL,
    scopes text[] NOT NULL DEFAULT '{read}',
    expires_at timestamptz,
    last_used_at timestamptz,
    revoked_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_mcp_access_tokens PRIMARY KEY (id),
    CONSTRAINT uq_mcp_access_tokens_token_hash UNIQUE (token_hash),
    CONSTRAINT uq_mcp_access_tokens_workspace_id_id UNIQUE (workspace_id, id),
    CONSTRAINT fk_mcp_access_tokens_workspace_id_workspaces
        FOREIGN KEY (workspace_id) REFERENCES workspaces (id) ON DELETE CASCADE,
    CONSTRAINT fk_mcp_access_tokens_user_id_users FOREIGN KEY (user_id) REFERENCES users (id),
    CONSTRAINT ck_mcp_access_tokens_token_hash CHECK (octet_length(token_hash) = 32),
    CONSTRAINT ck_mcp_access_tokens_name CHECK (length(name) BETWEEN 1 AND 100),
    CONSTRAINT ck_mcp_access_tokens_prefix CHECK (token_prefix ~ '^[A-Za-z0-9_]{4,24}$'),
    CONSTRAINT ck_mcp_access_tokens_scopes
        CHECK (scopes <@ ARRAY['read', 'propose']::text[] AND cardinality(scopes) >= 1)
);
CREATE INDEX ix_mcp_access_tokens_owner ON mcp_access_tokens (workspace_id, user_id);

-- ================================================================= tool invocations
CREATE TABLE tool_invocations (
    id uuid NOT NULL DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL,
    user_id uuid NOT NULL,
    run_id uuid,
    mcp_token_id uuid,
    mcp_connection_id uuid,
    origin text NOT NULL,
    tool_name text NOT NULL,
    permission text NOT NULL,
    idempotency_key text,
    status text NOT NULL DEFAULT 'started',
    arguments jsonb NOT NULL DEFAULT '{}'::jsonb,
    result_summary jsonb NOT NULL DEFAULT '{}'::jsonb,
    error_code text,
    duration_ms integer,
    changeset_id uuid,
    created_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz,
    CONSTRAINT pk_tool_invocations PRIMARY KEY (id),
    CONSTRAINT fk_tool_invocations_workspace_id_workspaces
        FOREIGN KEY (workspace_id) REFERENCES workspaces (id) ON DELETE CASCADE,
    CONSTRAINT fk_tool_invocations_run_same_workspace
        FOREIGN KEY (workspace_id, run_id) REFERENCES agent_runs (workspace_id, id)
        ON DELETE CASCADE,
    CONSTRAINT fk_tool_invocations_token_same_workspace
        FOREIGN KEY (workspace_id, mcp_token_id) REFERENCES mcp_access_tokens (workspace_id, id)
        ON DELETE SET NULL (mcp_token_id),
    CONSTRAINT ck_tool_invocations_origin
        CHECK (origin IN ('agent', 'mcp_server', 'mcp_client', 'voice')),
    CONSTRAINT ck_tool_invocations_tool_name CHECK (tool_name ~ '^[A-Za-z0-9_.:/-]{1,128}$'),
    CONSTRAINT ck_tool_invocations_permission
        CHECK (permission IN ('read', 'write', 'external_read', 'external_write')),
    CONSTRAINT ck_tool_invocations_status CHECK (status IN
        ('started', 'succeeded', 'failed', 'denied', 'awaiting_approval', 'cancelled')),
    CONSTRAINT ck_tool_invocations_idempotency_key
        CHECK (idempotency_key IS NULL OR length(idempotency_key) <= 200),
    CONSTRAINT ck_tool_invocations_error_code
        CHECK (error_code IS NULL OR error_code ~ '^[a-z][a-z0-9_]{0,63}$'),
    CONSTRAINT ck_tool_invocations_json CHECK (
        jsonb_typeof(arguments) = 'object' AND pg_column_size(arguments) <= 8192
        AND jsonb_typeof(result_summary) = 'object' AND pg_column_size(result_summary) <= 8192)
);
-- Idempotent tool execution inside an agent run (retries reuse the recorded result).
CREATE UNIQUE INDEX uq_tool_invocations_idempotency
    ON tool_invocations (workspace_id, idempotency_key) WHERE idempotency_key IS NOT NULL;
CREATE INDEX ix_tool_invocations_run ON tool_invocations (run_id, created_at);
CREATE INDEX ix_tool_invocations_workspace ON tool_invocations (workspace_id, created_at DESC);
CREATE INDEX ix_tool_invocations_connection
    ON tool_invocations (mcp_connection_id, created_at DESC) WHERE mcp_connection_id IS NOT NULL;

-- ================================================================= changesets
CREATE TABLE changesets (
    id uuid NOT NULL DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL,
    -- Target page. For create_page it is the pre-allocated id of the page to create, so no
    -- foreign key: the page row may not exist yet (or may be archived later).
    page_id uuid,
    agent_run_id uuid,
    actor_user_id uuid NOT NULL,
    origin text NOT NULL DEFAULT 'agent',
    operation_type text NOT NULL,
    status text NOT NULL DEFAULT 'awaiting_approval',
    source_revision bigint,
    resulting_revision bigint,
    operations jsonb NOT NULL DEFAULT '[]'::jsonb,
    inverse_operations jsonb,
    preview jsonb NOT NULL DEFAULT '{}'::jsonb,
    summary text NOT NULL DEFAULT '',
    conflict jsonb,
    error_code text,
    idempotency_key text,
    reverts_changeset_id uuid,
    reverted_by_changeset_id uuid,
    decided_by uuid,
    approved_at timestamptz,
    rejected_at timestamptz,
    applied_at timestamptz,
    reverted_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_changesets PRIMARY KEY (id),
    CONSTRAINT uq_changesets_workspace_id_id UNIQUE (workspace_id, id),
    CONSTRAINT fk_changesets_workspace_id_workspaces
        FOREIGN KEY (workspace_id) REFERENCES workspaces (id) ON DELETE CASCADE,
    CONSTRAINT fk_changesets_actor_user_id_users
        FOREIGN KEY (actor_user_id) REFERENCES users (id),
    CONSTRAINT fk_changesets_run_same_workspace
        FOREIGN KEY (workspace_id, agent_run_id) REFERENCES agent_runs (workspace_id, id)
        ON DELETE SET NULL (agent_run_id),
    CONSTRAINT fk_changesets_reverts_same_workspace
        FOREIGN KEY (workspace_id, reverts_changeset_id) REFERENCES changesets (workspace_id, id)
        ON DELETE SET NULL (reverts_changeset_id),
    CONSTRAINT ck_changesets_origin CHECK (origin IN ('agent', 'mcp', 'voice', 'user')),
    CONSTRAINT ck_changesets_operation_type CHECK (operation_type IN
        ('create_page', 'edit_page', 'rename_page', 'move_page', 'archive_page',
         'external_tool_call', 'revert')),
    CONSTRAINT ck_changesets_status CHECK (status IN
        ('draft', 'awaiting_approval', 'approved', 'rejected', 'applied', 'failed',
         'reverted', 'conflicted')),
    CONSTRAINT ck_changesets_summary_length CHECK (length(summary) <= 4000),
    CONSTRAINT ck_changesets_error_code
        CHECK (error_code IS NULL OR error_code ~ '^[a-z][a-z0-9_]{0,63}$'),
    CONSTRAINT ck_changesets_idempotency_key
        CHECK (idempotency_key IS NULL OR length(idempotency_key) <= 200),
    CONSTRAINT ck_changesets_json CHECK (
        jsonb_typeof(operations) = 'array' AND pg_column_size(operations) <= 262144
        AND (inverse_operations IS NULL OR (jsonb_typeof(inverse_operations) = 'array'
             AND pg_column_size(inverse_operations) <= 262144))
        AND jsonb_typeof(preview) = 'object' AND pg_column_size(preview) <= 524288
        AND (conflict IS NULL OR (jsonb_typeof(conflict) = 'object'
             AND pg_column_size(conflict) <= 16384)))
);
CREATE UNIQUE INDEX uq_changesets_idempotency
    ON changesets (workspace_id, idempotency_key) WHERE idempotency_key IS NOT NULL;
CREATE INDEX ix_changesets_actor ON changesets (workspace_id, actor_user_id, created_at DESC);
CREATE INDEX ix_changesets_run ON changesets (agent_run_id) WHERE agent_run_id IS NOT NULL;
CREATE INDEX ix_changesets_page ON changesets (workspace_id, page_id, created_at DESC);

ALTER TABLE tool_invocations ADD CONSTRAINT fk_tool_invocations_changeset_same_workspace
    FOREIGN KEY (workspace_id, changeset_id) REFERENCES changesets (workspace_id, id)
    ON DELETE SET NULL (changeset_id);

CREATE TABLE changeset_events (
    id bigint GENERATED ALWAYS AS IDENTITY,
    changeset_id uuid NOT NULL,
    workspace_id uuid NOT NULL,
    actor_user_id uuid NOT NULL,
    event text NOT NULL,
    detail jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_changeset_events PRIMARY KEY (id),
    CONSTRAINT fk_changeset_events_changeset_same_workspace
        FOREIGN KEY (workspace_id, changeset_id) REFERENCES changesets (workspace_id, id)
        ON DELETE CASCADE,
    CONSTRAINT ck_changeset_events_event CHECK (event IN
        ('proposed', 'approved', 'rejected', 'apply_started', 'applied', 'apply_failed',
         'conflicted', 'undo_requested', 'reverted')),
    CONSTRAINT ck_changeset_events_detail
        CHECK (jsonb_typeof(detail) = 'object' AND pg_column_size(detail) <= 8192)
);
CREATE INDEX ix_changeset_events_changeset ON changeset_events (changeset_id, id);

-- ================================================================= external MCP servers
CREATE TABLE mcp_connections (
    id uuid NOT NULL DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL,
    created_by uuid NOT NULL,
    name text NOT NULL,
    url text NOT NULL,
    transport text NOT NULL DEFAULT 'streamable_http',
    auth_type text NOT NULL DEFAULT 'none',
    enabled boolean NOT NULL DEFAULT true,
    status text NOT NULL DEFAULT 'untested',
    last_error_code text,
    last_checked_at timestamptz,
    server_info jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_mcp_connections PRIMARY KEY (id),
    CONSTRAINT uq_mcp_connections_workspace_id_id UNIQUE (workspace_id, id),
    CONSTRAINT uq_mcp_connections_workspace_name UNIQUE (workspace_id, name),
    CONSTRAINT fk_mcp_connections_workspace_id_workspaces
        FOREIGN KEY (workspace_id) REFERENCES workspaces (id) ON DELETE CASCADE,
    CONSTRAINT fk_mcp_connections_created_by_users
        FOREIGN KEY (created_by) REFERENCES users (id),
    CONSTRAINT ck_mcp_connections_name CHECK (length(name) BETWEEN 1 AND 100),
    CONSTRAINT ck_mcp_connections_url CHECK (url ~ '^https?://' AND length(url) <= 2048),
    CONSTRAINT ck_mcp_connections_transport CHECK (transport IN ('streamable_http')),
    CONSTRAINT ck_mcp_connections_auth_type CHECK (auth_type IN ('none', 'bearer', 'header')),
    CONSTRAINT ck_mcp_connections_status
        CHECK (status IN ('untested', 'connected', 'error', 'disabled')),
    CONSTRAINT ck_mcp_connections_error_code
        CHECK (last_error_code IS NULL OR last_error_code ~ '^[a-z][a-z0-9_]{0,63}$'),
    CONSTRAINT ck_mcp_connections_server_info
        CHECK (jsonb_typeof(server_info) = 'object' AND pg_column_size(server_info) <= 8192)
);

CREATE TABLE mcp_connection_secrets (
    connection_id uuid NOT NULL,
    workspace_id uuid NOT NULL,
    header_name text,
    ciphertext bytea NOT NULL,
    key_id text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_mcp_connection_secrets PRIMARY KEY (connection_id),
    CONSTRAINT fk_mcp_connection_secrets_connection_same_workspace
        FOREIGN KEY (workspace_id, connection_id) REFERENCES mcp_connections (workspace_id, id)
        ON DELETE CASCADE,
    CONSTRAINT ck_mcp_connection_secrets_header_name
        CHECK (header_name IS NULL OR header_name ~ '^[A-Za-z0-9-]{1,64}$'),
    CONSTRAINT ck_mcp_connection_secrets_ciphertext CHECK (octet_length(ciphertext) <= 8192),
    CONSTRAINT ck_mcp_connection_secrets_key_id CHECK (key_id ~ '^[A-Za-z0-9._-]{1,64}$')
);

CREATE TABLE mcp_tools (
    id uuid NOT NULL DEFAULT gen_random_uuid(),
    connection_id uuid NOT NULL,
    workspace_id uuid NOT NULL,
    name text NOT NULL,
    title text,
    description text NOT NULL DEFAULT '',
    input_schema jsonb NOT NULL DEFAULT '{}'::jsonb,
    output_schema jsonb,
    annotations jsonb NOT NULL DEFAULT '{}'::jsonb,
    schema_hash bytea NOT NULL,
    permission text NOT NULL DEFAULT 'disabled',
    discovered_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_mcp_tools PRIMARY KEY (id),
    CONSTRAINT uq_mcp_tools_connection_name UNIQUE (connection_id, name),
    CONSTRAINT fk_mcp_tools_connection_same_workspace
        FOREIGN KEY (workspace_id, connection_id) REFERENCES mcp_connections (workspace_id, id)
        ON DELETE CASCADE,
    CONSTRAINT ck_mcp_tools_name CHECK (name ~ '^[A-Za-z0-9_.-]{1,128}$'),
    CONSTRAINT ck_mcp_tools_title CHECK (title IS NULL OR length(title) <= 200),
    CONSTRAINT ck_mcp_tools_description CHECK (length(description) <= 2000),
    CONSTRAINT ck_mcp_tools_permission
        CHECK (permission IN ('disabled', 'read_only', 'approval_required')),
    CONSTRAINT ck_mcp_tools_schema_hash CHECK (octet_length(schema_hash) = 32),
    CONSTRAINT ck_mcp_tools_json CHECK (
        jsonb_typeof(input_schema) = 'object' AND pg_column_size(input_schema) <= 32768
        AND (output_schema IS NULL OR (jsonb_typeof(output_schema) = 'object'
             AND pg_column_size(output_schema) <= 32768))
        AND jsonb_typeof(annotations) = 'object' AND pg_column_size(annotations) <= 4096)
);

ALTER TABLE tool_invocations ADD CONSTRAINT fk_tool_invocations_connection_same_workspace
    FOREIGN KEY (workspace_id, mcp_connection_id) REFERENCES mcp_connections (workspace_id, id)
    ON DELETE SET NULL (mcp_connection_id);

-- ================================================================= voice sessions
CREATE TABLE voice_sessions (
    id uuid NOT NULL DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL,
    user_id uuid NOT NULL,
    conversation_id uuid,
    mode text NOT NULL DEFAULT 'ask',
    status text NOT NULL DEFAULT 'active',
    asr_provider text NOT NULL,
    tts_provider text NOT NULL,
    end_reason text,
    turns integer NOT NULL DEFAULT 0,
    metrics jsonb NOT NULL DEFAULT '{}'::jsonb,
    started_at timestamptz NOT NULL DEFAULT now(),
    ended_at timestamptz,
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_voice_sessions PRIMARY KEY (id),
    CONSTRAINT fk_voice_sessions_workspace_id_workspaces
        FOREIGN KEY (workspace_id) REFERENCES workspaces (id) ON DELETE CASCADE,
    CONSTRAINT fk_voice_sessions_user_id_users FOREIGN KEY (user_id) REFERENCES users (id),
    CONSTRAINT fk_voice_sessions_conversation_same_workspace
        FOREIGN KEY (workspace_id, conversation_id)
        REFERENCES conversations (workspace_id, id) ON DELETE SET NULL (conversation_id),
    CONSTRAINT ck_voice_sessions_mode CHECK (mode IN ('ask', 'delegate')),
    CONSTRAINT ck_voice_sessions_status CHECK (status IN ('active', 'ended', 'failed')),
    CONSTRAINT ck_voice_sessions_provider CHECK (
        asr_provider ~ '^[a-z][a-z0-9_]{0,31}$' AND tts_provider ~ '^[a-z][a-z0-9_]{0,31}$'),
    CONSTRAINT ck_voice_sessions_end_reason
        CHECK (end_reason IS NULL OR end_reason ~ '^[a-z][a-z0-9_]{0,63}$'),
    CONSTRAINT ck_voice_sessions_turns CHECK (turns >= 0),
    CONSTRAINT ck_voice_sessions_metrics
        CHECK (jsonb_typeof(metrics) = 'object' AND pg_column_size(metrics) <= 8192)
);
CREATE INDEX ix_voice_sessions_owner ON voice_sessions (workspace_id, user_id, started_at DESC);

-- ================================================================= updated_at triggers
CREATE TRIGGER trg_agent_runs_updated_at BEFORE UPDATE ON agent_runs
    FOR EACH ROW EXECUTE FUNCTION app_security.set_updated_at();
CREATE TRIGGER trg_changesets_updated_at BEFORE UPDATE ON changesets
    FOR EACH ROW EXECUTE FUNCTION app_security.set_updated_at();
CREATE TRIGGER trg_mcp_connections_updated_at BEFORE UPDATE ON mcp_connections
    FOR EACH ROW EXECUTE FUNCTION app_security.set_updated_at();
CREATE TRIGGER trg_mcp_connection_secrets_updated_at BEFORE UPDATE ON mcp_connection_secrets
    FOR EACH ROW EXECUTE FUNCTION app_security.set_updated_at();
CREATE TRIGGER trg_mcp_tools_updated_at BEFORE UPDATE ON mcp_tools
    FOR EACH ROW EXECUTE FUNCTION app_security.set_updated_at();
CREATE TRIGGER trg_voice_sessions_updated_at BEFORE UPDATE ON voice_sessions
    FOR EACH ROW EXECUTE FUNCTION app_security.set_updated_at();

-- ================================================================= MCP token resolution
-- Called by the MCP server before any user context exists. Returns one row for a valid,
-- unrevoked, unexpired token whose owner is still a member of the token's workspace
-- (with the member's current role), and records last use. Otherwise returns no rows.
CREATE FUNCTION app_security.resolve_mcp_token(p_token_hash bytea)
    RETURNS TABLE (token_id uuid, user_id uuid, workspace_id uuid, scopes text[], role text)
    LANGUAGE plpgsql VOLATILE SECURITY DEFINER
    SET search_path = ''
    AS $$
BEGIN
    RETURN QUERY
    UPDATE public.mcp_access_tokens AS t
       SET last_used_at = pg_catalog.now()
      FROM public.memberships AS m
     WHERE t.token_hash = p_token_hash
       AND t.revoked_at IS NULL
       AND (t.expires_at IS NULL OR t.expires_at > pg_catalog.now())
       AND m.workspace_id = t.workspace_id
       AND m.user_id = t.user_id
    RETURNING t.id, t.user_id, t.workspace_id, t.scopes, m.role;
END
$$;
GRANT SELECT (id, workspace_id, user_id, token_hash, scopes, expires_at, revoked_at)
    ON mcp_access_tokens TO devasya_authz;
GRANT UPDATE (last_used_at) ON mcp_access_tokens TO devasya_authz;
GRANT CREATE ON SCHEMA app_security TO devasya_authz;
ALTER FUNCTION app_security.resolve_mcp_token(bytea) OWNER TO devasya_authz;
REVOKE CREATE ON SCHEMA app_security FROM devasya_authz;

-- ================================================================= privileges
REVOKE ALL ON agent_runs, agent_run_events, tool_invocations, changesets, changeset_events,
    mcp_access_tokens, mcp_connections, mcp_connection_secrets, mcp_tools, voice_sessions
    FROM PUBLIC, devasya_app, devasya_invites, devasya_worker, devasya_collab;
REVOKE ALL ON agent_runs, agent_run_events, tool_invocations, changesets, changeset_events,
    mcp_connections, mcp_connection_secrets, mcp_tools, voice_sessions FROM devasya_authz;

-- Identity sequences got the M1 default sequence privileges; inserts into identity
-- columns do not need them.
REVOKE ALL ON SEQUENCE agent_run_events_id_seq, changeset_events_id_seq
    FROM PUBLIC, devasya_app, devasya_worker, devasya_collab;

-- devasya_app ------------------------------------------------------
GRANT SELECT ON agent_runs TO devasya_app;
GRANT INSERT (id, workspace_id, user_id, conversation_id, source, request, idempotency_key,
    limits, thread_id, deadline_at) ON agent_runs TO devasya_app;
GRANT UPDATE (cancel_requested_at, resume_requested_at) ON agent_runs TO devasya_app;
GRANT SELECT ON agent_run_events TO devasya_app;

GRANT SELECT, INSERT, UPDATE ON tool_invocations TO devasya_app;

GRANT SELECT ON changesets TO devasya_app;
GRANT INSERT (id, workspace_id, page_id, agent_run_id, actor_user_id, origin, operation_type,
    status, source_revision, operations, preview, summary, idempotency_key,
    reverts_changeset_id, inverse_operations) ON changesets TO devasya_app;
GRANT UPDATE (status, resulting_revision, inverse_operations, conflict, error_code,
    reverted_by_changeset_id, decided_by, approved_at, rejected_at, applied_at, reverted_at,
    page_id) ON changesets TO devasya_app;
GRANT SELECT, INSERT ON changeset_events TO devasya_app;

GRANT SELECT (id, workspace_id, user_id, name, token_prefix, scopes, expires_at,
    last_used_at, revoked_at, created_at) ON mcp_access_tokens TO devasya_app;
GRANT INSERT (id, workspace_id, user_id, name, token_hash, token_prefix, scopes, expires_at)
    ON mcp_access_tokens TO devasya_app;
GRANT UPDATE (revoked_at) ON mcp_access_tokens TO devasya_app;

GRANT SELECT, DELETE ON mcp_connections TO devasya_app;
GRANT INSERT (id, workspace_id, created_by, name, url, transport, auth_type, enabled)
    ON mcp_connections TO devasya_app;
GRANT UPDATE (name, url, auth_type, enabled, status, last_error_code, last_checked_at,
    server_info) ON mcp_connections TO devasya_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON mcp_connection_secrets TO devasya_app;
GRANT SELECT, INSERT, DELETE ON mcp_tools TO devasya_app;
GRANT UPDATE (title, description, input_schema, output_schema, annotations, schema_hash,
    permission, discovered_at) ON mcp_tools TO devasya_app;

GRANT SELECT, DELETE ON voice_sessions TO devasya_app;
GRANT INSERT (id, workspace_id, user_id, conversation_id, mode, asr_provider, tts_provider)
    ON voice_sessions TO devasya_app;
GRANT UPDATE (conversation_id, mode, status, end_reason, turns, metrics, ended_at)
    ON voice_sessions TO devasya_app;

-- devasya_worker (agent run lifecycle; no tenant content) -----------
GRANT SELECT ON agent_runs TO devasya_worker;
GRANT UPDATE (status, current_step, plan, summary, result, usage, error_code, attempts,
    checkpoint_id, lease_owner, lease_expires_at, resume_requested_at, started_at,
    waiting_since, completed_at, deadline_at) ON agent_runs TO devasya_worker;
GRANT SELECT, INSERT ON agent_run_events TO devasya_worker;
GRANT SELECT (id, workspace_id, agent_run_id, status, operation_type, page_id)
    ON changesets TO devasya_worker;
GRANT SELECT (id, run_id, status) ON tool_invocations TO devasya_worker;
GRANT UPDATE (status, error_code, completed_at) ON tool_invocations TO devasya_worker;

-- ================================================================= RLS
ALTER TABLE agent_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE agent_runs FORCE ROW LEVEL SECURITY;
ALTER TABLE agent_run_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE agent_run_events FORCE ROW LEVEL SECURITY;
ALTER TABLE tool_invocations ENABLE ROW LEVEL SECURITY;
ALTER TABLE tool_invocations FORCE ROW LEVEL SECURITY;
ALTER TABLE changesets ENABLE ROW LEVEL SECURITY;
ALTER TABLE changesets FORCE ROW LEVEL SECURITY;
ALTER TABLE changeset_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE changeset_events FORCE ROW LEVEL SECURITY;
ALTER TABLE mcp_access_tokens ENABLE ROW LEVEL SECURITY;
ALTER TABLE mcp_access_tokens FORCE ROW LEVEL SECURITY;
ALTER TABLE mcp_connections ENABLE ROW LEVEL SECURITY;
ALTER TABLE mcp_connections FORCE ROW LEVEL SECURITY;
ALTER TABLE mcp_connection_secrets ENABLE ROW LEVEL SECURITY;
ALTER TABLE mcp_connection_secrets FORCE ROW LEVEL SECURITY;
ALTER TABLE mcp_tools ENABLE ROW LEVEL SECURITY;
ALTER TABLE mcp_tools FORCE ROW LEVEL SECURITY;
ALTER TABLE voice_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE voice_sessions FORCE ROW LEVEL SECURITY;

-- agent runs: private to the creator while a member.
CREATE POLICY agent_runs_owner_select ON agent_runs FOR SELECT TO devasya_app
    USING (user_id = app_security.current_user_id()
           AND app_security.member_role(workspace_id) IS NOT NULL);
CREATE POLICY agent_runs_owner_insert ON agent_runs FOR INSERT TO devasya_app
    WITH CHECK (user_id = app_security.current_user_id()
                AND app_security.member_role(workspace_id) IS NOT NULL);
CREATE POLICY agent_runs_owner_update ON agent_runs FOR UPDATE TO devasya_app
    USING (user_id = app_security.current_user_id()
           AND app_security.member_role(workspace_id) IS NOT NULL)
    WITH CHECK (user_id = app_security.current_user_id());
CREATE POLICY agent_runs_worker_select ON agent_runs FOR SELECT TO devasya_worker
    USING (true);
CREATE POLICY agent_runs_worker_update ON agent_runs FOR UPDATE TO devasya_worker
    USING (true) WITH CHECK (true);

CREATE POLICY agent_run_events_owner_select ON agent_run_events FOR SELECT TO devasya_app
    USING (user_id = app_security.current_user_id()
           AND app_security.member_role(workspace_id) IS NOT NULL);
CREATE POLICY agent_run_events_worker_select ON agent_run_events FOR SELECT
    TO devasya_worker USING (true);
CREATE POLICY agent_run_events_worker_insert ON agent_run_events FOR INSERT
    TO devasya_worker WITH CHECK (true);

-- tool invocations: the invoking user sees their own; owners see the workspace audit.
CREATE POLICY tool_invocations_select ON tool_invocations FOR SELECT TO devasya_app
    USING ((user_id = app_security.current_user_id()
            AND app_security.member_role(workspace_id) IS NOT NULL)
           OR app_security.member_role(workspace_id) = 'owner');
CREATE POLICY tool_invocations_insert ON tool_invocations FOR INSERT TO devasya_app
    WITH CHECK (user_id = app_security.current_user_id()
                AND app_security.member_role(workspace_id) IS NOT NULL);
CREATE POLICY tool_invocations_update ON tool_invocations FOR UPDATE TO devasya_app
    USING (user_id = app_security.current_user_id()
           AND app_security.member_role(workspace_id) IS NOT NULL)
    WITH CHECK (user_id = app_security.current_user_id());
CREATE POLICY tool_invocations_worker_select ON tool_invocations FOR SELECT
    TO devasya_worker USING (true);
CREATE POLICY tool_invocations_worker_update ON tool_invocations FOR UPDATE
    TO devasya_worker USING (true) WITH CHECK (true);

-- changesets: private to the actor; writes need editor/owner at that moment.
CREATE POLICY changesets_actor_select ON changesets FOR SELECT TO devasya_app
    USING (actor_user_id = app_security.current_user_id()
           AND app_security.member_role(workspace_id) IS NOT NULL);
CREATE POLICY changesets_actor_insert ON changesets FOR INSERT TO devasya_app
    WITH CHECK (actor_user_id = app_security.current_user_id()
                AND app_security.member_role(workspace_id) IN ('owner', 'editor'));
CREATE POLICY changesets_actor_update ON changesets FOR UPDATE TO devasya_app
    USING (actor_user_id = app_security.current_user_id()
           AND app_security.member_role(workspace_id) IN ('owner', 'editor'))
    WITH CHECK (actor_user_id = app_security.current_user_id());
CREATE POLICY changesets_worker_select ON changesets FOR SELECT TO devasya_worker
    USING (true);

CREATE POLICY changeset_events_actor_select ON changeset_events FOR SELECT TO devasya_app
    USING (actor_user_id = app_security.current_user_id()
           AND app_security.member_role(workspace_id) IS NOT NULL);
CREATE POLICY changeset_events_actor_insert ON changeset_events FOR INSERT TO devasya_app
    WITH CHECK (actor_user_id = app_security.current_user_id()
                AND app_security.member_role(workspace_id) IS NOT NULL);

-- MCP access tokens: private to their user while a member.
CREATE POLICY mcp_access_tokens_owner_select ON mcp_access_tokens FOR SELECT TO devasya_app
    USING (user_id = app_security.current_user_id()
           AND app_security.member_role(workspace_id) IS NOT NULL);
CREATE POLICY mcp_access_tokens_owner_insert ON mcp_access_tokens FOR INSERT TO devasya_app
    WITH CHECK (user_id = app_security.current_user_id()
                AND app_security.member_role(workspace_id) IS NOT NULL);
CREATE POLICY mcp_access_tokens_owner_update ON mcp_access_tokens FOR UPDATE TO devasya_app
    USING (user_id = app_security.current_user_id())
    WITH CHECK (user_id = app_security.current_user_id());
CREATE POLICY mcp_access_tokens_authz_select ON mcp_access_tokens FOR SELECT
    TO devasya_authz USING (true);
CREATE POLICY mcp_access_tokens_authz_update ON mcp_access_tokens FOR UPDATE
    TO devasya_authz USING (true) WITH CHECK (true);

-- External MCP connections: members read, owners manage.
CREATE POLICY mcp_connections_member_select ON mcp_connections FOR SELECT TO devasya_app
    USING (app_security.member_role(workspace_id) IS NOT NULL);
CREATE POLICY mcp_connections_owner_insert ON mcp_connections FOR INSERT TO devasya_app
    WITH CHECK (app_security.member_role(workspace_id) = 'owner'
                AND created_by = app_security.current_user_id());
CREATE POLICY mcp_connections_owner_update ON mcp_connections FOR UPDATE TO devasya_app
    USING (app_security.member_role(workspace_id) = 'owner')
    WITH CHECK (app_security.member_role(workspace_id) = 'owner');
CREATE POLICY mcp_connections_owner_delete ON mcp_connections FOR DELETE TO devasya_app
    USING (app_security.member_role(workspace_id) = 'owner');
-- Ciphertext only; the members' read is needed to call an enabled tool on their behalf.
CREATE POLICY mcp_connection_secrets_member_select ON mcp_connection_secrets FOR SELECT
    TO devasya_app USING (app_security.member_role(workspace_id) IS NOT NULL);
CREATE POLICY mcp_connection_secrets_owner_insert ON mcp_connection_secrets FOR INSERT
    TO devasya_app WITH CHECK (app_security.member_role(workspace_id) = 'owner');
CREATE POLICY mcp_connection_secrets_owner_update ON mcp_connection_secrets FOR UPDATE
    TO devasya_app USING (app_security.member_role(workspace_id) = 'owner')
    WITH CHECK (app_security.member_role(workspace_id) = 'owner');
CREATE POLICY mcp_connection_secrets_owner_delete ON mcp_connection_secrets FOR DELETE
    TO devasya_app USING (app_security.member_role(workspace_id) = 'owner');
CREATE POLICY mcp_tools_member_select ON mcp_tools FOR SELECT TO devasya_app
    USING (app_security.member_role(workspace_id) IS NOT NULL);
CREATE POLICY mcp_tools_owner_insert ON mcp_tools FOR INSERT TO devasya_app
    WITH CHECK (app_security.member_role(workspace_id) = 'owner');
CREATE POLICY mcp_tools_owner_update ON mcp_tools FOR UPDATE TO devasya_app
    USING (app_security.member_role(workspace_id) = 'owner')
    WITH CHECK (app_security.member_role(workspace_id) = 'owner');
CREATE POLICY mcp_tools_owner_delete ON mcp_tools FOR DELETE TO devasya_app
    USING (app_security.member_role(workspace_id) = 'owner');

-- Voice sessions: private to their user while a member.
CREATE POLICY voice_sessions_owner_select ON voice_sessions FOR SELECT TO devasya_app
    USING (user_id = app_security.current_user_id()
           AND app_security.member_role(workspace_id) IS NOT NULL);
CREATE POLICY voice_sessions_owner_insert ON voice_sessions FOR INSERT TO devasya_app
    WITH CHECK (user_id = app_security.current_user_id()
                AND app_security.member_role(workspace_id) IS NOT NULL);
CREATE POLICY voice_sessions_owner_update ON voice_sessions FOR UPDATE TO devasya_app
    USING (user_id = app_security.current_user_id())
    WITH CHECK (user_id = app_security.current_user_id());
CREATE POLICY voice_sessions_owner_delete ON voice_sessions FOR DELETE TO devasya_app
    USING (user_id = app_security.current_user_id());

-- ================================================================= LangGraph checkpoints
CREATE SCHEMA agent_checkpoint;
REVOKE ALL ON SCHEMA agent_checkpoint FROM PUBLIC;
CREATE TABLE agent_checkpoint.checkpoint_migrations (v integer PRIMARY KEY);
CREATE TABLE agent_checkpoint.checkpoints (
    thread_id text NOT NULL,
    checkpoint_ns text NOT NULL DEFAULT '',
    checkpoint_id text NOT NULL,
    parent_checkpoint_id text,
    type text,
    checkpoint jsonb NOT NULL,
    metadata jsonb NOT NULL DEFAULT '{}',
    PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id)
);
CREATE TABLE agent_checkpoint.checkpoint_blobs (
    thread_id text NOT NULL,
    checkpoint_ns text NOT NULL DEFAULT '',
    channel text NOT NULL,
    version text NOT NULL,
    type text NOT NULL,
    blob bytea,
    PRIMARY KEY (thread_id, checkpoint_ns, channel, version)
);
CREATE TABLE agent_checkpoint.checkpoint_writes (
    thread_id text NOT NULL,
    checkpoint_ns text NOT NULL DEFAULT '',
    checkpoint_id text NOT NULL,
    task_id text NOT NULL,
    idx integer NOT NULL,
    channel text NOT NULL,
    type text,
    blob bytea NOT NULL,
    task_path text NOT NULL DEFAULT '',
    PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id, task_id, idx)
);
CREATE INDEX checkpoints_thread_id_idx ON agent_checkpoint.checkpoints (thread_id);
CREATE INDEX checkpoint_blobs_thread_id_idx ON agent_checkpoint.checkpoint_blobs (thread_id);
CREATE INDEX checkpoint_writes_thread_id_idx ON agent_checkpoint.checkpoint_writes (thread_id);
INSERT INTO agent_checkpoint.checkpoint_migrations (v)
    SELECT generate_series(0, %(versions)s - 1);
GRANT USAGE ON SCHEMA agent_checkpoint TO devasya_worker;
GRANT SELECT ON agent_checkpoint.checkpoint_migrations TO devasya_worker;
GRANT SELECT, INSERT, UPDATE, DELETE ON agent_checkpoint.checkpoints,
    agent_checkpoint.checkpoint_blobs, agent_checkpoint.checkpoint_writes TO devasya_worker;
""".replace("%(versions)s", str(CHECKPOINT_SCHEMA_VERSIONS))

# Grants on a SECURITY DEFINER function must be made by its owner (see 0005).
_FUNCTION_ACL = """
SET LOCAL ROLE devasya_authz;
REVOKE ALL ON FUNCTION app_security.resolve_mcp_token(bytea) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION app_security.resolve_mcp_token(bytea) TO devasya_app;
RESET ROLE;
"""

_DOWNGRADE = """
DROP SCHEMA IF EXISTS agent_checkpoint CASCADE;
DROP TABLE IF EXISTS voice_sessions;
ALTER TABLE IF EXISTS tool_invocations
    DROP CONSTRAINT IF EXISTS fk_tool_invocations_connection_same_workspace,
    DROP CONSTRAINT IF EXISTS fk_tool_invocations_changeset_same_workspace;
DROP TABLE IF EXISTS mcp_tools;
DROP TABLE IF EXISTS mcp_connection_secrets;
DROP TABLE IF EXISTS mcp_connections;
DROP TABLE IF EXISTS changeset_events;
DROP TABLE IF EXISTS changesets;
DROP TABLE IF EXISTS tool_invocations;
DROP FUNCTION IF EXISTS app_security.resolve_mcp_token(bytea);
DROP TABLE IF EXISTS mcp_access_tokens;
DROP TABLE IF EXISTS agent_run_events;
DROP TABLE IF EXISTS agent_runs;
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
    _execute_script(_FUNCTION_ACL)


def downgrade() -> None:
    _execute_script(_DOWNGRADE)
