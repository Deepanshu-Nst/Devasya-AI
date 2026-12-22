"""M6 multi-agent workflows, M7 knowledge graph, M8 security events.

Revision ID: 0007
Revises: 0006

Contract: docs/architecture/m6-m8-integration-contract.md.

Ownership and privileges:

* ``agent_runs.workflow`` selects the orchestration graph (``delegate`` is the M4
  single-agent graph; the others are supervisor workflows) and ``agent_runs.context`` holds
  small caller-supplied workflow inputs (for example ``page_id``). Both are set by the
  caller at creation and never change.
* ``agent_subtasks``: the supervisor's typed subtasks (agent, dependencies, status, typed
  output). Written by the agent worker (``devasya_worker``) only; private to the run's user.
* ``kg_*``: the knowledge graph, a rebuildable projection of workspace pages. Written by the
  indexing worker (``devasya_worker``); readable by every current member of the workspace
  (the same visibility as the blocks it is derived from). Members with the editor or owner
  role may confirm or reject an extracted relationship and approve or dismiss a duplicate
  candidate; the merge itself is executed by the worker. Every node and edge row holds its
  extraction method and model version; ``kg_evidence`` links it to the source page and
  block. Deleting a page cascades to its evidence; the worker then retires nodes and edges
  that have no evidence left (``status = 'deleted'``).
* ``security_events``: detections and denials (prompt injection, tool denials, SSRF blocks).
  Inserted by the API and by the workers; readable by workspace owners only. Details are
  sanitized summaries, never content or secrets.
* Retention: the worker role may delete ``agent_run_events``, ``tool_invocations``,
  ``voice_sessions`` and ``security_events`` rows (reading only ids and timestamps) for the
  retention job.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from alembic import context, op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NODE_TYPES = (
    "person",
    "organization",
    "project",
    "document",
    "page",
    "task",
    "decision",
    "event",
    "concept",
    "topic",
    "tool",
    "custom",
)
EDGE_TYPES = (
    "WORKS_ON",
    "CREATED",
    "OWNS",
    "BELONGS_TO",
    "DEPENDS_ON",
    "RELATED_TO",
    "MENTIONS",
    "DECIDED_IN",
    "SUPERSEDES",
    "CONTRADICTS",
    "DERIVED_FROM",
    "ASSIGNED_TO",
    "PARTICIPATED_IN",
)
WORKFLOWS = ("delegate", "research", "plan_execute", "maintenance", "complex")
AGENTS = ("supervisor", "research", "knowledge", "planning", "execution", "verification")


def _in(values: Sequence[str]) -> str:
    return ", ".join(f"'{v}'" for v in values)


# Interpolates module constants only (no external input).
_UPGRADE = rf"""
-- ================================================================= workflows
ALTER TABLE agent_runs ADD COLUMN workflow text NOT NULL DEFAULT 'delegate',
    ADD COLUMN context jsonb NOT NULL DEFAULT '{{}}'::jsonb,
    ADD CONSTRAINT ck_agent_runs_workflow CHECK (workflow IN ({_in(WORKFLOWS)})),
    -- Caller-supplied workflow inputs (for example the page a maintenance run processes).
    ADD CONSTRAINT ck_agent_runs_context
        CHECK (jsonb_typeof(context) = 'object' AND pg_column_size(context) <= 2048);

CREATE TABLE agent_subtasks (
    id uuid NOT NULL DEFAULT gen_random_uuid(),
    run_id uuid NOT NULL,
    workspace_id uuid NOT NULL,
    user_id uuid NOT NULL,
    key text NOT NULL,
    agent text NOT NULL,
    title text NOT NULL,
    depends_on text[] NOT NULL DEFAULT '{{}}',
    status text NOT NULL DEFAULT 'pending',
    input jsonb NOT NULL DEFAULT '{{}}'::jsonb,
    output jsonb NOT NULL DEFAULT '{{}}'::jsonb,
    attempts integer NOT NULL DEFAULT 0,
    error_code text,
    started_at timestamptz,
    completed_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_agent_subtasks PRIMARY KEY (id),
    CONSTRAINT uq_agent_subtasks_run_key UNIQUE (run_id, key),
    CONSTRAINT fk_agent_subtasks_run_same_workspace
        FOREIGN KEY (workspace_id, run_id) REFERENCES agent_runs (workspace_id, id)
        ON DELETE CASCADE,
    CONSTRAINT ck_agent_subtasks_key CHECK (key ~ '^[a-z0-9][a-z0-9_.-]{{0,63}}$'),
    CONSTRAINT ck_agent_subtasks_agent CHECK (agent IN ({_in(AGENTS)})),
    CONSTRAINT ck_agent_subtasks_title CHECK (length(title) BETWEEN 1 AND 200),
    CONSTRAINT ck_agent_subtasks_status CHECK (status IN
        ('pending', 'running', 'done', 'failed', 'skipped', 'cancelled')),
    CONSTRAINT ck_agent_subtasks_depends CHECK (cardinality(depends_on) <= 16),
    CONSTRAINT ck_agent_subtasks_attempts CHECK (attempts >= 0),
    CONSTRAINT ck_agent_subtasks_error_code
        CHECK (error_code IS NULL OR error_code ~ '^[a-z][a-z0-9_]{{0,63}}$'),
    CONSTRAINT ck_agent_subtasks_json CHECK (
        jsonb_typeof(input) = 'object' AND pg_column_size(input) <= 16384
        AND jsonb_typeof(output) = 'object' AND pg_column_size(output) <= 65536)
);
CREATE INDEX ix_agent_subtasks_run ON agent_subtasks (run_id, created_at);
CREATE TRIGGER trg_agent_subtasks_updated_at BEFORE UPDATE ON agent_subtasks
    FOR EACH ROW EXECUTE FUNCTION app_security.set_updated_at();

-- ================================================================= knowledge graph
CREATE TABLE kg_nodes (
    id uuid NOT NULL DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL,
    type text NOT NULL,
    custom_type text,
    name text NOT NULL,
    normalized_name text NOT NULL,
    aliases text[] NOT NULL DEFAULT '{{}}',
    summary text NOT NULL DEFAULT '',
    properties jsonb NOT NULL DEFAULT '{{}}'::jsonb,
    page_id uuid,
    status text NOT NULL DEFAULT 'active',
    merged_into_id uuid,
    confidence real NOT NULL DEFAULT 0.5,
    mention_count integer NOT NULL DEFAULT 0,
    extraction_method text NOT NULL,
    model_version text NOT NULL,
    name_embedding vector(384),
    embedding_model_key text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    deleted_at timestamptz,
    CONSTRAINT pk_kg_nodes PRIMARY KEY (id),
    CONSTRAINT uq_kg_nodes_workspace_id_id UNIQUE (workspace_id, id),
    CONSTRAINT fk_kg_nodes_workspace_id_workspaces
        FOREIGN KEY (workspace_id) REFERENCES workspaces (id) ON DELETE CASCADE,
    CONSTRAINT fk_kg_nodes_page_same_workspace
        FOREIGN KEY (workspace_id, page_id) REFERENCES pages (workspace_id, id)
        ON DELETE SET NULL (page_id),
    CONSTRAINT fk_kg_nodes_merged_into_same_workspace
        FOREIGN KEY (workspace_id, merged_into_id) REFERENCES kg_nodes (workspace_id, id)
        ON DELETE SET NULL (merged_into_id),
    CONSTRAINT ck_kg_nodes_type CHECK (type IN ({_in(NODE_TYPES)})),
    CONSTRAINT ck_kg_nodes_custom_type CHECK (
        (type = 'custom') = (custom_type IS NOT NULL)
        AND (custom_type IS NULL OR custom_type ~ '^[a-z][a-z0-9_]{{0,39}}$')),
    CONSTRAINT ck_kg_nodes_name CHECK (length(name) BETWEEN 1 AND 200
        AND length(normalized_name) BETWEEN 1 AND 200),
    CONSTRAINT ck_kg_nodes_aliases CHECK (cardinality(aliases) <= 32),
    CONSTRAINT ck_kg_nodes_summary CHECK (length(summary) <= 1000),
    CONSTRAINT ck_kg_nodes_status CHECK (status IN ('active', 'merged', 'deleted')),
    CONSTRAINT ck_kg_nodes_merged CHECK ((status = 'merged') = (merged_into_id IS NOT NULL)),
    CONSTRAINT ck_kg_nodes_confidence CHECK (confidence >= 0 AND confidence <= 1),
    CONSTRAINT ck_kg_nodes_mentions CHECK (mention_count >= 0),
    CONSTRAINT ck_kg_nodes_method CHECK (extraction_method ~ '^[a-z][a-z0-9_:.-]{{0,63}}$'),
    CONSTRAINT ck_kg_nodes_model_version CHECK (length(model_version) BETWEEN 1 AND 200),
    CONSTRAINT ck_kg_nodes_properties
        CHECK (jsonb_typeof(properties) = 'object' AND pg_column_size(properties) <= 8192)
);
-- No duplicate active entity per type and normalized name in a workspace.
CREATE UNIQUE INDEX uq_kg_nodes_active_name ON kg_nodes (workspace_id, type, normalized_name)
    WHERE status = 'active';
CREATE INDEX ix_kg_nodes_workspace_type ON kg_nodes (workspace_id, type) WHERE status = 'active';
CREATE INDEX ix_kg_nodes_page ON kg_nodes (workspace_id, page_id) WHERE page_id IS NOT NULL;
CREATE INDEX ix_kg_nodes_name_trgm ON kg_nodes USING gin (normalized_name gin_trgm_ops);
CREATE INDEX ix_kg_nodes_name_embedding ON kg_nodes
    USING hnsw (name_embedding vector_cosine_ops) WHERE name_embedding IS NOT NULL;
CREATE TRIGGER trg_kg_nodes_updated_at BEFORE UPDATE ON kg_nodes
    FOR EACH ROW EXECUTE FUNCTION app_security.set_updated_at();

CREATE TABLE kg_edges (
    id uuid NOT NULL DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL,
    source_node_id uuid NOT NULL,
    target_node_id uuid NOT NULL,
    type text NOT NULL,
    status text NOT NULL DEFAULT 'inferred',
    basis text NOT NULL,
    confidence real NOT NULL DEFAULT 0.5,
    weight real NOT NULL DEFAULT 1,
    properties jsonb NOT NULL DEFAULT '{{}}'::jsonb,
    extraction_method text NOT NULL,
    model_version text NOT NULL,
    decided_by uuid,
    decided_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    deleted_at timestamptz,
    CONSTRAINT pk_kg_edges PRIMARY KEY (id),
    CONSTRAINT uq_kg_edges_workspace_id_id UNIQUE (workspace_id, id),
    CONSTRAINT uq_kg_edges_triple UNIQUE (workspace_id, source_node_id, target_node_id, type),
    CONSTRAINT fk_kg_edges_source_same_workspace
        FOREIGN KEY (workspace_id, source_node_id) REFERENCES kg_nodes (workspace_id, id)
        ON DELETE CASCADE,
    CONSTRAINT fk_kg_edges_target_same_workspace
        FOREIGN KEY (workspace_id, target_node_id) REFERENCES kg_nodes (workspace_id, id)
        ON DELETE CASCADE,
    CONSTRAINT fk_kg_edges_decided_by_users FOREIGN KEY (decided_by) REFERENCES users (id)
        ON DELETE SET NULL,
    CONSTRAINT ck_kg_edges_not_self CHECK (source_node_id <> target_node_id),
    CONSTRAINT ck_kg_edges_type CHECK (type IN ({_in(EDGE_TYPES)})),
    -- inferred: extracted, not verified; confirmed: structural fact or a user confirmed it.
    CONSTRAINT ck_kg_edges_status
        CHECK (status IN ('inferred', 'confirmed', 'rejected', 'deleted')),
    CONSTRAINT ck_kg_edges_basis CHECK (basis IN ('structural', 'extracted', 'user')),
    CONSTRAINT ck_kg_edges_confidence CHECK (confidence >= 0 AND confidence <= 1),
    CONSTRAINT ck_kg_edges_weight CHECK (weight >= 0),
    CONSTRAINT ck_kg_edges_decided CHECK ((decided_by IS NULL) OR (decided_at IS NOT NULL)),
    CONSTRAINT ck_kg_edges_method CHECK (extraction_method ~ '^[a-z][a-z0-9_:.-]{{0,63}}$'),
    CONSTRAINT ck_kg_edges_model_version CHECK (length(model_version) BETWEEN 1 AND 200),
    CONSTRAINT ck_kg_edges_properties
        CHECK (jsonb_typeof(properties) = 'object' AND pg_column_size(properties) <= 4096)
);
CREATE INDEX ix_kg_edges_source ON kg_edges (workspace_id, source_node_id)
    WHERE status IN ('inferred', 'confirmed');
CREATE INDEX ix_kg_edges_target ON kg_edges (workspace_id, target_node_id)
    WHERE status IN ('inferred', 'confirmed');
CREATE TRIGGER trg_kg_edges_updated_at BEFORE UPDATE ON kg_edges
    FOR EACH ROW EXECUTE FUNCTION app_security.set_updated_at();

CREATE TABLE kg_evidence (
    id bigint GENERATED ALWAYS AS IDENTITY,
    workspace_id uuid NOT NULL,
    node_id uuid,
    edge_id uuid,
    page_id uuid NOT NULL,
    source_block_id text,
    snippet text NOT NULL DEFAULT '',
    extraction_method text NOT NULL,
    model_version text NOT NULL,
    confidence real NOT NULL DEFAULT 0.5,
    page_version bigint,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_kg_evidence PRIMARY KEY (id),
    CONSTRAINT fk_kg_evidence_node_same_workspace
        FOREIGN KEY (workspace_id, node_id) REFERENCES kg_nodes (workspace_id, id)
        ON DELETE CASCADE,
    CONSTRAINT fk_kg_evidence_edge_same_workspace
        FOREIGN KEY (workspace_id, edge_id) REFERENCES kg_edges (workspace_id, id)
        ON DELETE CASCADE,
    CONSTRAINT fk_kg_evidence_page_same_workspace
        FOREIGN KEY (workspace_id, page_id) REFERENCES pages (workspace_id, id)
        ON DELETE CASCADE,
    CONSTRAINT ck_kg_evidence_subject CHECK ((node_id IS NULL) <> (edge_id IS NULL)),
    CONSTRAINT ck_kg_evidence_block CHECK (source_block_id IS NULL
        OR length(source_block_id) BETWEEN 1 AND 128),
    CONSTRAINT ck_kg_evidence_snippet CHECK (length(snippet) <= 400),
    CONSTRAINT ck_kg_evidence_method CHECK (extraction_method ~ '^[a-z][a-z0-9_:.-]{{0,63}}$'),
    CONSTRAINT ck_kg_evidence_model_version CHECK (length(model_version) BETWEEN 1 AND 200),
    CONSTRAINT ck_kg_evidence_confidence CHECK (confidence >= 0 AND confidence <= 1)
);
CREATE INDEX ix_kg_evidence_node ON kg_evidence (node_id) WHERE node_id IS NOT NULL;
CREATE INDEX ix_kg_evidence_edge ON kg_evidence (edge_id) WHERE edge_id IS NOT NULL;
CREATE INDEX ix_kg_evidence_page ON kg_evidence (workspace_id, page_id);

-- Incremental extraction state, one row per page.
CREATE TABLE kg_page_state (
    page_id uuid NOT NULL,
    workspace_id uuid NOT NULL,
    extracted_version bigint,
    status text NOT NULL DEFAULT 'pending',
    content_type text,
    content_type_confidence real,
    classifier_version text,
    extractor_version text,
    entity_count integer NOT NULL DEFAULT 0,
    edge_count integer NOT NULL DEFAULT 0,
    error_code text,
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_kg_page_state PRIMARY KEY (page_id),
    CONSTRAINT fk_kg_page_state_page_same_workspace
        FOREIGN KEY (workspace_id, page_id) REFERENCES pages (workspace_id, id)
        ON DELETE CASCADE,
    CONSTRAINT ck_kg_page_state_status CHECK (status IN
        ('pending', 'extracting', 'extracted', 'failed', 'skipped')),
    CONSTRAINT ck_kg_page_state_content_type CHECK (content_type IS NULL
        OR content_type ~ '^[a-z][a-z0-9_]{{0,39}}$'),
    CONSTRAINT ck_kg_page_state_confidence CHECK (content_type_confidence IS NULL
        OR (content_type_confidence >= 0 AND content_type_confidence <= 1)),
    CONSTRAINT ck_kg_page_state_counts CHECK (entity_count >= 0 AND edge_count >= 0),
    CONSTRAINT ck_kg_page_state_error_code
        CHECK (error_code IS NULL OR error_code ~ '^[a-z][a-z0-9_]{{0,63}}$')
);
CREATE INDEX ix_kg_page_state_workspace ON kg_page_state (workspace_id, status);
CREATE TRIGGER trg_kg_page_state_updated_at BEFORE UPDATE ON kg_page_state
    FOR EACH ROW EXECUTE FUNCTION app_security.set_updated_at();

-- Possible duplicates the resolver did not merge automatically.
CREATE TABLE kg_merge_candidates (
    id uuid NOT NULL DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL,
    node_id uuid NOT NULL,
    duplicate_node_id uuid NOT NULL,
    score real NOT NULL,
    reasons jsonb NOT NULL DEFAULT '{{}}'::jsonb,
    status text NOT NULL DEFAULT 'open',
    decided_by uuid,
    decided_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_kg_merge_candidates PRIMARY KEY (id),
    CONSTRAINT uq_kg_merge_candidates_pair UNIQUE (workspace_id, node_id, duplicate_node_id),
    CONSTRAINT fk_kg_merge_candidates_node_same_workspace
        FOREIGN KEY (workspace_id, node_id) REFERENCES kg_nodes (workspace_id, id)
        ON DELETE CASCADE,
    CONSTRAINT fk_kg_merge_candidates_duplicate_same_workspace
        FOREIGN KEY (workspace_id, duplicate_node_id) REFERENCES kg_nodes (workspace_id, id)
        ON DELETE CASCADE,
    CONSTRAINT fk_kg_merge_candidates_decided_by_users
        FOREIGN KEY (decided_by) REFERENCES users (id) ON DELETE SET NULL,
    CONSTRAINT ck_kg_merge_candidates_distinct CHECK (node_id <> duplicate_node_id),
    CONSTRAINT ck_kg_merge_candidates_score CHECK (score >= 0 AND score <= 1),
    CONSTRAINT ck_kg_merge_candidates_status CHECK (status IN
        ('open', 'approved', 'merged', 'dismissed')),
    CONSTRAINT ck_kg_merge_candidates_reasons
        CHECK (jsonb_typeof(reasons) = 'object' AND pg_column_size(reasons) <= 4096)
);
CREATE INDEX ix_kg_merge_candidates_open ON kg_merge_candidates (workspace_id, status);
CREATE TRIGGER trg_kg_merge_candidates_updated_at BEFORE UPDATE ON kg_merge_candidates
    FOR EACH ROW EXECUTE FUNCTION app_security.set_updated_at();

-- ================================================================= security events
CREATE TABLE security_events (
    id bigint GENERATED ALWAYS AS IDENTITY,
    workspace_id uuid NOT NULL,
    user_id uuid,
    run_id uuid,
    category text NOT NULL,
    source text NOT NULL,
    severity text NOT NULL,
    detector text NOT NULL,
    details jsonb NOT NULL DEFAULT '{{}}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_security_events PRIMARY KEY (id),
    CONSTRAINT fk_security_events_workspace_id_workspaces
        FOREIGN KEY (workspace_id) REFERENCES workspaces (id) ON DELETE CASCADE,
    CONSTRAINT ck_security_events_category CHECK (category IN
        ('prompt_injection', 'tool_denied', 'ssrf_blocked', 'approval_required',
         'unsupported_claim', 'sensitive_data', 'rate_limited')),
    CONSTRAINT ck_security_events_source CHECK (source IN
        ('ask', 'agent', 'mcp_server', 'mcp_client', 'voice', 'ingestion', 'graph')),
    CONSTRAINT ck_security_events_severity CHECK (severity IN ('low', 'medium', 'high')),
    CONSTRAINT ck_security_events_detector CHECK (detector ~ '^[a-z][a-z0-9_:.-]{{0,63}}$'),
    CONSTRAINT ck_security_events_details
        CHECK (jsonb_typeof(details) = 'object' AND pg_column_size(details) <= 4096)
);
CREATE INDEX ix_security_events_workspace ON security_events (workspace_id, created_at DESC);

-- ================================================================= privileges
REVOKE ALL ON agent_subtasks, kg_nodes, kg_edges, kg_evidence, kg_page_state,
    kg_merge_candidates, security_events
    FROM PUBLIC, devasya_app, devasya_invites, devasya_worker, devasya_collab, devasya_authz;
REVOKE ALL ON SEQUENCE kg_evidence_id_seq, security_events_id_seq
    FROM PUBLIC, devasya_app, devasya_worker, devasya_collab;

-- devasya_app ------------------------------------------------------
REVOKE INSERT ON agent_runs FROM devasya_app;
GRANT INSERT (id, workspace_id, user_id, conversation_id, source, request, idempotency_key,
    limits, thread_id, deadline_at, workflow, context) ON agent_runs TO devasya_app;
GRANT SELECT ON agent_subtasks TO devasya_app;
GRANT SELECT (id, workspace_id, type, custom_type, name, normalized_name, aliases, summary,
    properties, page_id, status, merged_into_id, confidence, mention_count,
    extraction_method, model_version, created_at, updated_at, deleted_at)
    ON kg_nodes TO devasya_app;
GRANT SELECT ON kg_edges, kg_evidence, kg_page_state, kg_merge_candidates TO devasya_app;
GRANT UPDATE (status, decided_by, decided_at) ON kg_edges TO devasya_app;
GRANT UPDATE (status, decided_by, decided_at) ON kg_merge_candidates TO devasya_app;
GRANT SELECT, INSERT ON security_events TO devasya_app;

-- devasya_worker ---------------------------------------------------
GRANT SELECT ON agent_subtasks TO devasya_worker;
GRANT INSERT (id, run_id, workspace_id, user_id, key, agent, title, depends_on, status,
    input) ON agent_subtasks TO devasya_worker;
GRANT UPDATE (status, output, attempts, error_code, started_at, completed_at)
    ON agent_subtasks TO devasya_worker;
GRANT SELECT, INSERT, UPDATE, DELETE ON kg_nodes, kg_edges, kg_evidence, kg_page_state,
    kg_merge_candidates TO devasya_worker;
GRANT INSERT ON security_events TO devasya_worker;
-- Graph extraction: page hierarchy (BELONGS_TO) and block nesting / inline page links.
GRANT SELECT (parent_page_id) ON pages TO devasya_worker;
GRANT SELECT (properties, depth) ON blocks TO devasya_worker;
-- Retention job (safety/retention.py): delete rows older than RETENTION_*_DAYS.
GRANT SELECT (id, created_at), DELETE ON security_events TO devasya_worker;
GRANT DELETE ON agent_run_events TO devasya_worker;
GRANT SELECT (id, created_at), DELETE ON tool_invocations TO devasya_worker;
GRANT SELECT (id, started_at, ended_at), DELETE ON voice_sessions TO devasya_worker;

-- ================================================================= RLS
ALTER TABLE agent_subtasks ENABLE ROW LEVEL SECURITY;
ALTER TABLE agent_subtasks FORCE ROW LEVEL SECURITY;
ALTER TABLE kg_nodes ENABLE ROW LEVEL SECURITY;
ALTER TABLE kg_nodes FORCE ROW LEVEL SECURITY;
ALTER TABLE kg_edges ENABLE ROW LEVEL SECURITY;
ALTER TABLE kg_edges FORCE ROW LEVEL SECURITY;
ALTER TABLE kg_evidence ENABLE ROW LEVEL SECURITY;
ALTER TABLE kg_evidence FORCE ROW LEVEL SECURITY;
ALTER TABLE kg_page_state ENABLE ROW LEVEL SECURITY;
ALTER TABLE kg_page_state FORCE ROW LEVEL SECURITY;
ALTER TABLE kg_merge_candidates ENABLE ROW LEVEL SECURITY;
ALTER TABLE kg_merge_candidates FORCE ROW LEVEL SECURITY;
ALTER TABLE security_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE security_events FORCE ROW LEVEL SECURITY;

CREATE POLICY agent_subtasks_owner_select ON agent_subtasks FOR SELECT TO devasya_app
    USING (user_id = app_security.current_user_id()
           AND app_security.member_role(workspace_id) IS NOT NULL);
CREATE POLICY agent_subtasks_worker_select ON agent_subtasks FOR SELECT TO devasya_worker
    USING (true);
CREATE POLICY agent_subtasks_worker_insert ON agent_subtasks FOR INSERT TO devasya_worker
    WITH CHECK (true);
CREATE POLICY agent_subtasks_worker_update ON agent_subtasks FOR UPDATE TO devasya_worker
    USING (true) WITH CHECK (true);

-- graph: visible to current members (same visibility as blocks).
CREATE POLICY kg_nodes_member_select ON kg_nodes FOR SELECT TO devasya_app
    USING (app_security.member_role(workspace_id) IS NOT NULL);
CREATE POLICY kg_edges_member_select ON kg_edges FOR SELECT TO devasya_app
    USING (app_security.member_role(workspace_id) IS NOT NULL);
CREATE POLICY kg_edges_editor_update ON kg_edges FOR UPDATE TO devasya_app
    USING (app_security.member_role(workspace_id) IN ('owner', 'editor'))
    WITH CHECK (app_security.member_role(workspace_id) IN ('owner', 'editor')
                AND status IN ('confirmed', 'rejected', 'inferred')
                AND decided_by = app_security.current_user_id());
CREATE POLICY kg_evidence_member_select ON kg_evidence FOR SELECT TO devasya_app
    USING (app_security.member_role(workspace_id) IS NOT NULL);
CREATE POLICY kg_page_state_member_select ON kg_page_state FOR SELECT TO devasya_app
    USING (app_security.member_role(workspace_id) IS NOT NULL);
CREATE POLICY kg_merge_candidates_member_select ON kg_merge_candidates FOR SELECT
    TO devasya_app USING (app_security.member_role(workspace_id) IS NOT NULL);
CREATE POLICY kg_merge_candidates_editor_update ON kg_merge_candidates FOR UPDATE
    TO devasya_app
    USING (app_security.member_role(workspace_id) IN ('owner', 'editor') AND status = 'open')
    WITH CHECK (app_security.member_role(workspace_id) IN ('owner', 'editor')
                AND status IN ('approved', 'dismissed')
                AND decided_by = app_security.current_user_id());

CREATE POLICY kg_nodes_worker_all ON kg_nodes FOR ALL TO devasya_worker
    USING (true) WITH CHECK (true);
CREATE POLICY kg_edges_worker_all ON kg_edges FOR ALL TO devasya_worker
    USING (true) WITH CHECK (true);
CREATE POLICY kg_evidence_worker_all ON kg_evidence FOR ALL TO devasya_worker
    USING (true) WITH CHECK (true);
CREATE POLICY kg_page_state_worker_all ON kg_page_state FOR ALL TO devasya_worker
    USING (true) WITH CHECK (true);
CREATE POLICY kg_merge_candidates_worker_all ON kg_merge_candidates FOR ALL TO devasya_worker
    USING (true) WITH CHECK (true);

-- security events: owners read; members record events about their own requests.
CREATE POLICY security_events_owner_select ON security_events FOR SELECT TO devasya_app
    USING (app_security.member_role(workspace_id) = 'owner');
CREATE POLICY security_events_member_insert ON security_events FOR INSERT TO devasya_app
    WITH CHECK (app_security.member_role(workspace_id) IS NOT NULL
                AND (user_id IS NULL OR user_id = app_security.current_user_id()));
CREATE POLICY security_events_worker_insert ON security_events FOR INSERT TO devasya_worker
    WITH CHECK (true);

-- retention (worker): deletes only; selection limited to ids and timestamps.
CREATE POLICY security_events_worker_select ON security_events FOR SELECT TO devasya_worker
    USING (true);
CREATE POLICY security_events_worker_delete ON security_events FOR DELETE TO devasya_worker
    USING (true);
CREATE POLICY agent_run_events_worker_delete ON agent_run_events FOR DELETE TO devasya_worker
    USING (true);
CREATE POLICY tool_invocations_worker_delete ON tool_invocations FOR DELETE TO devasya_worker
    USING (true);
CREATE POLICY voice_sessions_worker_select ON voice_sessions FOR SELECT TO devasya_worker
    USING (true);
CREATE POLICY voice_sessions_worker_delete ON voice_sessions FOR DELETE TO devasya_worker
    USING (true);
"""  # noqa: S608

_DOWNGRADE = """
DROP POLICY IF EXISTS agent_run_events_worker_delete ON agent_run_events;
DROP POLICY IF EXISTS tool_invocations_worker_delete ON tool_invocations;
DROP POLICY IF EXISTS voice_sessions_worker_select ON voice_sessions;
DROP POLICY IF EXISTS voice_sessions_worker_delete ON voice_sessions;
REVOKE DELETE ON agent_run_events FROM devasya_worker;
REVOKE DELETE ON tool_invocations FROM devasya_worker;
REVOKE SELECT (created_at) ON tool_invocations FROM devasya_worker;
REVOKE ALL ON voice_sessions FROM devasya_worker;
REVOKE SELECT (parent_page_id) ON pages FROM devasya_worker;
REVOKE SELECT (properties, depth) ON blocks FROM devasya_worker;
DROP TABLE IF EXISTS security_events;
DROP TABLE IF EXISTS kg_merge_candidates;
DROP TABLE IF EXISTS kg_page_state;
DROP TABLE IF EXISTS kg_evidence;
DROP TABLE IF EXISTS kg_edges;
DROP TABLE IF EXISTS kg_nodes;
DROP TABLE IF EXISTS agent_subtasks;
REVOKE INSERT ON agent_runs FROM devasya_app;
ALTER TABLE agent_runs DROP CONSTRAINT IF EXISTS ck_agent_runs_workflow,
    DROP CONSTRAINT IF EXISTS ck_agent_runs_context,
    DROP COLUMN IF EXISTS workflow, DROP COLUMN IF EXISTS context;
GRANT INSERT (id, workspace_id, user_id, conversation_id, source, request, idempotency_key,
    limits, thread_id, deadline_at) ON agent_runs TO devasya_app;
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
