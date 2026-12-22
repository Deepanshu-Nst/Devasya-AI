"""M3 knowledge engine: block projection columns, full-text search, embeddings, indexing
status, conversations, messages and citations.

Revision ID: 0004
Revises: 0003

Ownership of derived data (docs/architecture/knowledge-engine.md):

* ``blocks`` is a rebuildable projection of the canonical Yjs document. Only the collab
  service (``devasya_collab``) writes it, in the same transaction that stores the Yjs
  state and increments ``page_documents.version``. The API role loses its M2 write
  privileges on ``blocks``.
* ``block_embeddings`` and ``page_index_status`` are written by the indexing worker
  (``devasya_worker``). The worker gains read access to block text and page titles, the
  minimum it needs to embed them.
* Retrieval runs as ``devasya_app`` under RLS: every block, embedding and page row is
  filtered by ``app_security.member_role`` in the database, in addition to the explicit
  workspace filter in each query.
* Conversations, messages and citations are private to their creator (and require a
  current membership).

Embedding storage is fixed at 384 dimensions (BAAI/bge-small-en-v1.5, cosine). A model
with a different dimension needs a new migration; rows are always filtered by
``model_key`` so models are never mixed.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from alembic import context, op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Keep in sync with devasya_api.db.models.EMBEDDING_DIMENSIONS and the SQL below.
EMBEDDING_DIMENSIONS = 384

_UPGRADE = r"""
-- ----------------------------------------------------------------- block projection
ALTER TABLE blocks
    ADD COLUMN source_block_id text,
    ADD COLUMN text text NOT NULL DEFAULT '',
    ADD COLUMN heading_path text[] NOT NULL DEFAULT '{}',
    -- heading_path joined with ' / ' (array_to_string is not immutable, so the
    -- projection writes this text form for the generated search vector).
    ADD COLUMN heading_context text NOT NULL DEFAULT '',
    ADD COLUMN depth integer NOT NULL DEFAULT 0,
    ADD COLUMN ordinal integer NOT NULL DEFAULT 0,
    ADD COLUMN content_hash bytea,
    ADD COLUMN search_vector tsvector GENERATED ALWAYS AS (
        setweight(to_tsvector('english'::regconfig, text), 'A')
        || setweight(to_tsvector('english'::regconfig, heading_context), 'B')
    ) STORED,
    ADD CONSTRAINT uq_blocks_page_source_block_id UNIQUE (page_id, source_block_id),
    ADD CONSTRAINT ck_blocks_source_block_id
        CHECK (source_block_id IS NULL OR length(source_block_id) BETWEEN 1 AND 128),
    ADD CONSTRAINT ck_blocks_text_length CHECK (length(text) <= 20000),
    ADD CONSTRAINT ck_blocks_heading_path CHECK (cardinality(heading_path) <= 16),
    ADD CONSTRAINT ck_blocks_heading_context CHECK (length(heading_context) <= 4000),
    ADD CONSTRAINT ck_blocks_depth CHECK (depth BETWEEN 0 AND 64),
    ADD CONSTRAINT ck_blocks_ordinal CHECK (ordinal >= 0),
    ADD CONSTRAINT ck_blocks_content_hash
        CHECK (content_hash IS NULL OR octet_length(content_hash) = 32);
CREATE INDEX ix_blocks_search_vector ON blocks USING gin (search_vector);
CREATE INDEX ix_blocks_page_ordinal ON blocks (workspace_id, page_id, ordinal);

ALTER TABLE pages
    ADD COLUMN title_search tsvector
        GENERATED ALWAYS AS (to_tsvector('english'::regconfig, title)) STORED;
CREATE INDEX ix_pages_title_search ON pages USING gin (title_search)
    WHERE archived_at IS NULL;

-- ----------------------------------------------------------------- indexing status
CREATE TABLE page_index_status (
    page_id uuid NOT NULL,
    workspace_id uuid NOT NULL,
    status text NOT NULL DEFAULT 'pending',
    projected_revision bigint NOT NULL DEFAULT 0,
    indexed_revision bigint,
    embedding_model text,
    block_count integer NOT NULL DEFAULT 0,
    embedded_count integer NOT NULL DEFAULT 0,
    attempts integer NOT NULL DEFAULT 0,
    failed_stage text,
    last_error text,
    last_error_at timestamptz,
    indexed_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_page_index_status PRIMARY KEY (page_id),
    CONSTRAINT fk_page_index_status_page_same_workspace
        FOREIGN KEY (workspace_id, page_id) REFERENCES pages (workspace_id, id)
        ON DELETE CASCADE,
    CONSTRAINT ck_page_index_status_status
        CHECK (status IN ('pending', 'processing', 'indexed', 'failed', 'stale')),
    CONSTRAINT ck_page_index_status_revisions CHECK (
        projected_revision >= 0 AND (indexed_revision IS NULL OR indexed_revision >= 0)),
    CONSTRAINT ck_page_index_status_failed_stage
        CHECK (failed_stage IS NULL OR failed_stage IN ('projection', 'embedding')),
    -- Error class and a short sanitized message only, never document text.
    CONSTRAINT ck_page_index_status_last_error
        CHECK (last_error IS NULL OR length(last_error) <= 500),
    CONSTRAINT ck_page_index_status_counts
        CHECK (block_count >= 0 AND embedded_count >= 0 AND attempts >= 0)
);
CREATE INDEX ix_page_index_status_workspace ON page_index_status (workspace_id, status);

-- ----------------------------------------------------------------- embeddings
CREATE TABLE block_embeddings (
    block_id uuid NOT NULL,
    workspace_id uuid NOT NULL,
    page_id uuid NOT NULL,
    model_key text NOT NULL,
    model_name text NOT NULL,
    model_revision text NOT NULL,
    dimensions smallint NOT NULL,
    embedding vector(384) NOT NULL,
    content_hash bytea NOT NULL,
    source_revision bigint NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_block_embeddings PRIMARY KEY (block_id, model_key),
    CONSTRAINT fk_block_embeddings_block_same_page
        FOREIGN KEY (workspace_id, page_id, block_id)
        REFERENCES blocks (workspace_id, page_id, id) ON DELETE CASCADE,
    CONSTRAINT ck_block_embeddings_dimensions CHECK (dimensions = 384),
    CONSTRAINT ck_block_embeddings_model_key
        CHECK (model_key ~ '^[A-Za-z0-9][A-Za-z0-9._/@:-]{0,199}$'),
    CONSTRAINT ck_block_embeddings_content_hash CHECK (octet_length(content_hash) = 32),
    CONSTRAINT ck_block_embeddings_source_revision CHECK (source_revision >= 0)
);
CREATE INDEX ix_block_embeddings_workspace_model
    ON block_embeddings (workspace_id, model_key);
CREATE INDEX ix_block_embeddings_page ON block_embeddings (workspace_id, page_id);
-- Approximate nearest neighbour (cosine). Queries add workspace/model filters and enable
-- pgvector iterative scans so filtered searches still return enough candidates.
CREATE INDEX ix_block_embeddings_hnsw ON block_embeddings
    USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64);

-- ----------------------------------------------------------------- conversations
CREATE TABLE conversations (
    id uuid NOT NULL DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL,
    user_id uuid NOT NULL,
    title text NOT NULL DEFAULT '',
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_conversations PRIMARY KEY (id),
    CONSTRAINT uq_conversations_workspace_id_id UNIQUE (workspace_id, id),
    CONSTRAINT fk_conversations_workspace_id_workspaces
        FOREIGN KEY (workspace_id) REFERENCES workspaces (id) ON DELETE CASCADE,
    CONSTRAINT fk_conversations_user_id_users FOREIGN KEY (user_id) REFERENCES users (id),
    CONSTRAINT ck_conversations_title_length CHECK (length(title) <= 200)
);
CREATE INDEX ix_conversations_owner
    ON conversations (workspace_id, user_id, updated_at DESC, id DESC);

CREATE TABLE messages (
    id uuid NOT NULL DEFAULT gen_random_uuid(),
    conversation_id uuid NOT NULL,
    workspace_id uuid NOT NULL,
    user_id uuid NOT NULL,
    role text NOT NULL,
    content text NOT NULL DEFAULT '',
    status text NOT NULL,
    error_code text,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz,
    CONSTRAINT pk_messages PRIMARY KEY (id),
    CONSTRAINT uq_messages_workspace_conversation_id UNIQUE (workspace_id, conversation_id, id),
    CONSTRAINT fk_messages_conversation_same_workspace
        FOREIGN KEY (workspace_id, conversation_id)
        REFERENCES conversations (workspace_id, id) ON DELETE CASCADE,
    CONSTRAINT ck_messages_role CHECK (role IN ('user', 'assistant')),
    CONSTRAINT ck_messages_status
        CHECK (status IN ('pending', 'streaming', 'completed', 'failed', 'cancelled')),
    CONSTRAINT ck_messages_content_length CHECK (length(content) <= 40000),
    CONSTRAINT ck_messages_error_code
        CHECK (error_code IS NULL OR error_code ~ '^[a-z][a-z0-9_]{0,63}$'),
    CONSTRAINT ck_messages_metadata
        CHECK (jsonb_typeof(metadata) = 'object' AND pg_column_size(metadata) <= 16384)
);
CREATE INDEX ix_messages_conversation ON messages (conversation_id, created_at, id);

CREATE TABLE message_citations (
    id uuid NOT NULL DEFAULT gen_random_uuid(),
    message_id uuid NOT NULL,
    conversation_id uuid NOT NULL,
    workspace_id uuid NOT NULL,
    user_id uuid NOT NULL,
    ref_label text NOT NULL,
    ordinal smallint NOT NULL,
    page_id uuid NOT NULL,
    block_id uuid,
    source_block_id text,
    source_revision bigint NOT NULL,
    page_title text NOT NULL DEFAULT '',
    heading_path text[] NOT NULL DEFAULT '{}',
    excerpt text NOT NULL DEFAULT '',
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_message_citations PRIMARY KEY (id),
    CONSTRAINT uq_message_citations_message_ref UNIQUE (message_id, ref_label),
    CONSTRAINT fk_message_citations_message_same_conversation
        FOREIGN KEY (workspace_id, conversation_id, message_id)
        REFERENCES messages (workspace_id, conversation_id, id) ON DELETE CASCADE,
    CONSTRAINT fk_message_citations_page_same_workspace
        FOREIGN KEY (workspace_id, page_id) REFERENCES pages (workspace_id, id)
        ON DELETE CASCADE,
    -- A re-projection may delete the block later; the citation keeps its snapshot.
    CONSTRAINT fk_message_citations_block_same_page
        FOREIGN KEY (workspace_id, page_id, block_id)
        REFERENCES blocks (workspace_id, page_id, id) ON DELETE SET NULL (block_id),
    CONSTRAINT ck_message_citations_ref_label CHECK (ref_label ~ '^S[1-9][0-9]{0,2}$'),
    CONSTRAINT ck_message_citations_ordinal CHECK (ordinal BETWEEN 1 AND 100),
    CONSTRAINT ck_message_citations_excerpt_length CHECK (length(excerpt) <= 1200),
    CONSTRAINT ck_message_citations_title_length CHECK (length(page_title) <= 500),
    CONSTRAINT ck_message_citations_metadata
        CHECK (jsonb_typeof(metadata) = 'object' AND pg_column_size(metadata) <= 4096)
);
CREATE INDEX ix_message_citations_message ON message_citations (message_id, ordinal);

CREATE TRIGGER trg_page_index_status_updated_at BEFORE UPDATE ON page_index_status
    FOR EACH ROW EXECUTE FUNCTION app_security.set_updated_at();
CREATE TRIGGER trg_block_embeddings_updated_at BEFORE UPDATE ON block_embeddings
    FOR EACH ROW EXECUTE FUNCTION app_security.set_updated_at();
CREATE TRIGGER trg_conversations_updated_at BEFORE UPDATE ON conversations
    FOR EACH ROW EXECUTE FUNCTION app_security.set_updated_at();
CREATE TRIGGER trg_messages_updated_at BEFORE UPDATE ON messages
    FOR EACH ROW EXECUTE FUNCTION app_security.set_updated_at();

-- ----------------------------------------------------------------- privileges
REVOKE ALL ON page_index_status, block_embeddings, conversations, messages, message_citations
    FROM PUBLIC, devasya_app, devasya_authz, devasya_invites, devasya_worker, devasya_collab;

-- devasya_app: blocks become read-only (the projection is written by collab only).
REVOKE INSERT, UPDATE, DELETE ON blocks FROM devasya_app;
DROP POLICY blocks_editor_insert ON blocks;
DROP POLICY blocks_editor_update ON blocks;
DROP POLICY blocks_editor_delete ON blocks;
GRANT SELECT ON page_index_status TO devasya_app;
GRANT SELECT (block_id, workspace_id, page_id, model_key, dimensions, embedding,
    source_revision) ON block_embeddings TO devasya_app;
GRANT SELECT, DELETE ON conversations TO devasya_app;
GRANT INSERT (id, workspace_id, user_id, title) ON conversations TO devasya_app;
GRANT UPDATE (title) ON conversations TO devasya_app;
GRANT SELECT ON messages TO devasya_app;
GRANT INSERT (id, conversation_id, workspace_id, user_id, role, content, status, error_code,
    metadata, completed_at) ON messages TO devasya_app;
GRANT UPDATE (content, status, error_code, metadata, completed_at) ON messages TO devasya_app;
GRANT SELECT ON message_citations TO devasya_app;
GRANT INSERT (id, message_id, conversation_id, workspace_id, user_id, ref_label, ordinal,
    page_id, block_id, source_block_id, source_revision, page_title, heading_path, excerpt,
    metadata) ON message_citations TO devasya_app;

-- devasya_collab: writes the projection, its status row and the projection event.
GRANT SELECT (id, workspace_id, page_id, source_block_id, parent_block_id, block_type,
    position, ordinal, depth, content_hash, source_revision) ON blocks TO devasya_collab;
GRANT INSERT (id, workspace_id, page_id, source_block_id, block_type, parent_block_id,
    properties, position, ordinal, depth, text, heading_path, heading_context, content_hash,
    source_revision) ON blocks TO devasya_collab;
GRANT UPDATE (block_type, parent_block_id, properties, position, ordinal, depth, text,
    heading_path, heading_context, content_hash, source_revision) ON blocks TO devasya_collab;
GRANT DELETE ON blocks TO devasya_collab;
GRANT SELECT (page_id, workspace_id, status, projected_revision, indexed_revision)
    ON page_index_status TO devasya_collab;
GRANT INSERT (page_id, workspace_id, status, projected_revision, block_count, failed_stage,
    last_error, last_error_at) ON page_index_status TO devasya_collab;
GRANT UPDATE (status, projected_revision, block_count, failed_stage, last_error,
    last_error_at) ON page_index_status TO devasya_collab;
GRANT INSERT (id, workspace_id, actor_user_id, aggregate_type, aggregate_id, event_type,
    payload) ON outbox_events TO devasya_collab;

-- devasya_worker: reads what it embeds, writes embeddings and indexing status.
GRANT SELECT (id, workspace_id, page_id, source_block_id, block_type, text, heading_path,
    heading_context, ordinal, content_hash, source_revision) ON blocks TO devasya_worker;
GRANT SELECT (id, workspace_id, title, archived_at) ON pages TO devasya_worker;
GRANT SELECT (id, workspace_id, page_id, version) ON page_documents TO devasya_worker;
GRANT SELECT, INSERT, UPDATE, DELETE ON block_embeddings TO devasya_worker;
GRANT SELECT, INSERT, UPDATE ON page_index_status TO devasya_worker;
-- The reindex command (run as the worker role) requests indexing through the outbox.
GRANT INSERT (id, workspace_id, actor_user_id, aggregate_type, aggregate_id, event_type,
    payload) ON outbox_events TO devasya_worker;

-- ----------------------------------------------------------------- RLS
ALTER TABLE page_index_status ENABLE ROW LEVEL SECURITY;
ALTER TABLE page_index_status FORCE ROW LEVEL SECURITY;
ALTER TABLE block_embeddings ENABLE ROW LEVEL SECURITY;
ALTER TABLE block_embeddings FORCE ROW LEVEL SECURITY;
ALTER TABLE conversations ENABLE ROW LEVEL SECURITY;
ALTER TABLE conversations FORCE ROW LEVEL SECURITY;
ALTER TABLE messages ENABLE ROW LEVEL SECURITY;
ALTER TABLE messages FORCE ROW LEVEL SECURITY;
ALTER TABLE message_citations ENABLE ROW LEVEL SECURITY;
ALTER TABLE message_citations FORCE ROW LEVEL SECURITY;

CREATE POLICY blocks_collab_select ON blocks FOR SELECT TO devasya_collab USING (true);
CREATE POLICY blocks_collab_insert ON blocks FOR INSERT TO devasya_collab WITH CHECK (true);
CREATE POLICY blocks_collab_update ON blocks FOR UPDATE TO devasya_collab
    USING (true) WITH CHECK (true);
CREATE POLICY blocks_collab_delete ON blocks FOR DELETE TO devasya_collab USING (true);
CREATE POLICY blocks_worker_select ON blocks FOR SELECT TO devasya_worker USING (true);
CREATE POLICY pages_worker_select ON pages FOR SELECT TO devasya_worker USING (true);
CREATE POLICY page_documents_worker_select ON page_documents FOR SELECT TO devasya_worker
    USING (true);

CREATE POLICY page_index_status_member_select ON page_index_status FOR SELECT TO devasya_app
    USING (app_security.member_role(workspace_id) IS NOT NULL);
CREATE POLICY page_index_status_collab_select ON page_index_status
    FOR SELECT TO devasya_collab USING (true);
CREATE POLICY page_index_status_collab_insert ON page_index_status
    FOR INSERT TO devasya_collab WITH CHECK (true);
CREATE POLICY page_index_status_collab_update ON page_index_status
    FOR UPDATE TO devasya_collab USING (true) WITH CHECK (true);
CREATE POLICY page_index_status_worker_select ON page_index_status
    FOR SELECT TO devasya_worker USING (true);
CREATE POLICY page_index_status_worker_insert ON page_index_status
    FOR INSERT TO devasya_worker WITH CHECK (true);
CREATE POLICY page_index_status_worker_update ON page_index_status
    FOR UPDATE TO devasya_worker USING (true) WITH CHECK (true);

CREATE POLICY block_embeddings_member_select ON block_embeddings FOR SELECT TO devasya_app
    USING (app_security.member_role(workspace_id) IS NOT NULL);
CREATE POLICY block_embeddings_worker_select ON block_embeddings
    FOR SELECT TO devasya_worker USING (true);
CREATE POLICY block_embeddings_worker_insert ON block_embeddings
    FOR INSERT TO devasya_worker WITH CHECK (true);
CREATE POLICY block_embeddings_worker_update ON block_embeddings
    FOR UPDATE TO devasya_worker USING (true) WITH CHECK (true);
CREATE POLICY block_embeddings_worker_delete ON block_embeddings
    FOR DELETE TO devasya_worker USING (true);

-- The collab service may only append projection events (no actor, page aggregate).
CREATE POLICY outbox_events_collab_insert ON outbox_events FOR INSERT TO devasya_collab
    WITH CHECK (actor_user_id IS NULL AND aggregate_type = 'page'
                AND event_type = 'page.projection.updated');

CREATE POLICY outbox_events_worker_insert ON outbox_events FOR INSERT TO devasya_worker
    WITH CHECK (actor_user_id IS NULL AND aggregate_type = 'page'
                AND event_type = 'page.index.requested');

-- Conversations are private to their creator, and only while they are still a member.
CREATE POLICY conversations_owner_select ON conversations FOR SELECT TO devasya_app
    USING (user_id = app_security.current_user_id()
           AND app_security.member_role(workspace_id) IS NOT NULL);
CREATE POLICY conversations_owner_insert ON conversations FOR INSERT TO devasya_app
    WITH CHECK (user_id = app_security.current_user_id()
                AND app_security.member_role(workspace_id) IS NOT NULL);
CREATE POLICY conversations_owner_update ON conversations FOR UPDATE TO devasya_app
    USING (user_id = app_security.current_user_id()
           AND app_security.member_role(workspace_id) IS NOT NULL)
    WITH CHECK (user_id = app_security.current_user_id());
CREATE POLICY conversations_owner_delete ON conversations FOR DELETE TO devasya_app
    USING (user_id = app_security.current_user_id()
           AND app_security.member_role(workspace_id) IS NOT NULL);

CREATE POLICY messages_owner_select ON messages FOR SELECT TO devasya_app
    USING (user_id = app_security.current_user_id()
           AND app_security.member_role(workspace_id) IS NOT NULL);
CREATE POLICY messages_owner_insert ON messages FOR INSERT TO devasya_app
    WITH CHECK (user_id = app_security.current_user_id()
                AND app_security.member_role(workspace_id) IS NOT NULL
                AND EXISTS (SELECT 1 FROM conversations AS c
                            WHERE c.id = conversation_id
                              AND c.workspace_id = messages.workspace_id
                              AND c.user_id = app_security.current_user_id()));
CREATE POLICY messages_owner_update ON messages FOR UPDATE TO devasya_app
    USING (user_id = app_security.current_user_id()
           AND app_security.member_role(workspace_id) IS NOT NULL)
    WITH CHECK (user_id = app_security.current_user_id());

CREATE POLICY message_citations_owner_select ON message_citations FOR SELECT TO devasya_app
    USING (user_id = app_security.current_user_id()
           AND app_security.member_role(workspace_id) IS NOT NULL);
CREATE POLICY message_citations_owner_insert ON message_citations FOR INSERT TO devasya_app
    WITH CHECK (user_id = app_security.current_user_id()
                AND app_security.member_role(workspace_id) IS NOT NULL
                AND EXISTS (SELECT 1 FROM messages AS m
                            WHERE m.id = message_id
                              AND m.conversation_id = message_citations.conversation_id
                              AND m.user_id = app_security.current_user_id()));
"""

_DOWNGRADE = """
DROP POLICY IF EXISTS outbox_events_worker_insert ON outbox_events;
REVOKE INSERT ON outbox_events FROM devasya_worker;
DROP POLICY IF EXISTS outbox_events_collab_insert ON outbox_events;
REVOKE INSERT ON outbox_events FROM devasya_collab;
DROP POLICY IF EXISTS page_documents_worker_select ON page_documents;
REVOKE SELECT ON page_documents FROM devasya_worker;
DROP POLICY IF EXISTS pages_worker_select ON pages;
REVOKE SELECT ON pages FROM devasya_worker;
DROP POLICY IF EXISTS blocks_worker_select ON blocks;
DROP POLICY IF EXISTS blocks_collab_select ON blocks;
DROP POLICY IF EXISTS blocks_collab_insert ON blocks;
DROP POLICY IF EXISTS blocks_collab_update ON blocks;
DROP POLICY IF EXISTS blocks_collab_delete ON blocks;
REVOKE ALL ON blocks FROM devasya_worker, devasya_collab;

DROP TABLE IF EXISTS message_citations;
DROP TABLE IF EXISTS messages;
DROP TABLE IF EXISTS conversations;
DROP TABLE IF EXISTS block_embeddings;
DROP TABLE IF EXISTS page_index_status;

DROP INDEX IF EXISTS ix_pages_title_search;
ALTER TABLE pages DROP COLUMN IF EXISTS title_search;

DROP INDEX IF EXISTS ix_blocks_page_ordinal;
DROP INDEX IF EXISTS ix_blocks_search_vector;
ALTER TABLE blocks
    DROP CONSTRAINT IF EXISTS uq_blocks_page_source_block_id,
    DROP COLUMN IF EXISTS search_vector,
    DROP COLUMN IF EXISTS content_hash,
    DROP COLUMN IF EXISTS ordinal,
    DROP COLUMN IF EXISTS depth,
    DROP COLUMN IF EXISTS heading_context,
    DROP COLUMN IF EXISTS heading_path,
    DROP COLUMN IF EXISTS text,
    DROP COLUMN IF EXISTS source_block_id;

-- Restore the M2 API privileges on blocks.
GRANT SELECT, DELETE ON blocks TO devasya_app;
GRANT INSERT (id, workspace_id, page_id, block_type, parent_block_id, properties, position,
    source_revision) ON blocks TO devasya_app;
GRANT UPDATE (block_type, parent_block_id, properties, position, source_revision)
    ON blocks TO devasya_app;
CREATE POLICY blocks_editor_insert ON blocks FOR INSERT TO devasya_app
    WITH CHECK (app_security.member_role(workspace_id) IN ('owner', 'editor'));
CREATE POLICY blocks_editor_update ON blocks FOR UPDATE TO devasya_app
    USING (app_security.member_role(workspace_id) IN ('owner', 'editor'))
    WITH CHECK (app_security.member_role(workspace_id) IN ('owner', 'editor'));
CREATE POLICY blocks_editor_delete ON blocks FOR DELETE TO devasya_app
    USING (app_security.member_role(workspace_id) IN ('owner', 'editor'));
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
