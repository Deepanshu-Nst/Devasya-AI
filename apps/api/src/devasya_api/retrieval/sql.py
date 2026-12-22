"""SQL for hybrid retrieval. Runs as ``devasya_app`` inside a tenant transaction (RLS).

Every statement repeats the explicit workspace filter and the archived-page exclusion, in
addition to the row level security policies. ``page_ids`` filters are applied inside SQL.
"""

from __future__ import annotations

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PG_UUID

_UUID_ARRAY = ARRAY(PG_UUID(as_uuid=True))

# Lexical: block full-text hits plus page-title hits (represented by the page's first
# non-empty block). The query is stemmed with the 'english' configuration and its lexemes
# are OR-ed (natural-language questions rarely have every term in one block; the M3
# evaluation measured 0.45 candidates per query with AND semantics). The stemmed lexemes
# are rebuilt with the 'simple' configuration so they are not stemmed twice; ts_rank_cd
# (cover density) still ranks blocks that contain more of the terms, closer together,
# higher. Both scores use ts_rank_cd with length normalisation 32 (rank / (rank + 1)),
# so they share a 0..1 scale; a block takes the larger of its scores. An empty tsquery
# (stop words only) yields no rows.
LEXICAL = text(
    """
    WITH terms AS (
        SELECT lexeme FROM unnest(tsvector_to_array(to_tsvector('english', :query))) AS lexeme
        ORDER BY lexeme LIMIT 32
    ),
    q AS (
        -- NULL when the query has no lexemes (stop words only): matches nothing.
        SELECT to_tsquery('simple', string_agg(
            '''' || replace(replace(lexeme, chr(92), ''), '''', '''''') || '''', ' | ')) AS tsq
        FROM terms
    ),
    block_hits AS (
        SELECT b.id AS block_id, ts_rank_cd(b.search_vector, q.tsq, 32) AS score
        FROM q, blocks b
        JOIN pages p ON p.id = b.page_id AND p.workspace_id = b.workspace_id
        WHERE b.workspace_id = :workspace_id AND p.archived_at IS NULL
          AND numnode(q.tsq) > 0 AND b.search_vector @@ q.tsq
          AND (CAST(:page_ids AS uuid[]) IS NULL OR b.page_id = ANY(CAST(:page_ids AS uuid[])))
        ORDER BY score DESC, b.id
        LIMIT :limit
    ),
    title_hits AS (
        SELECT block_id, score FROM (
            SELECT DISTINCT ON (p.id) b.id AS block_id,
                   ts_rank_cd(p.title_search, q.tsq, 32) AS score
            FROM q, pages p
            JOIN blocks b ON b.page_id = p.id AND b.workspace_id = p.workspace_id
            WHERE p.workspace_id = :workspace_id AND p.archived_at IS NULL
              AND numnode(q.tsq) > 0 AND p.title_search @@ q.tsq AND b.text <> ''
              AND (CAST(:page_ids AS uuid[]) IS NULL OR p.id = ANY(CAST(:page_ids AS uuid[])))
            ORDER BY p.id, b.ordinal, b.id
        ) per_page
        ORDER BY score DESC, block_id
        LIMIT :limit
    )
    SELECT block_id FROM (
        SELECT block_id, score FROM block_hits
        UNION ALL
        SELECT block_id, score FROM title_hits
    ) hits
    GROUP BY block_id
    ORDER BY max(score) DESC, block_id
    LIMIT :limit
    """
).bindparams(bindparam("page_ids", type_=_UUID_ARRAY))

# Semantic: cosine distance over the model's own vectors, only for embeddings that match
# the block's current revision (stale vectors are ignored). The MATERIALIZED CTE keeps
# HNSW iterative scans (relaxed_order) exact after the final ORDER BY.
SEMANTIC = text(
    """
    WITH relaxed AS MATERIALIZED (
        SELECT e.block_id, e.embedding <=> CAST(:qvec AS vector) AS distance
        FROM block_embeddings e
        JOIN blocks b
          ON b.id = e.block_id AND b.workspace_id = e.workspace_id AND b.page_id = e.page_id
        JOIN pages p ON p.id = b.page_id AND p.workspace_id = b.workspace_id
        WHERE e.workspace_id = :workspace_id AND e.model_key = :model_key
          AND e.source_revision = b.source_revision
          AND p.archived_at IS NULL AND b.text <> ''
          AND (CAST(:page_ids AS uuid[]) IS NULL OR b.page_id = ANY(CAST(:page_ids AS uuid[])))
        ORDER BY e.embedding <=> CAST(:qvec AS vector)
        LIMIT :limit
    )
    SELECT block_id FROM relaxed ORDER BY distance, block_id
    """
).bindparams(bindparam("page_ids", type_=_UUID_ARRAY))

# Candidate rows for the final result, fetched once for all selected ids.
CANDIDATES = text(
    """
    SELECT b.id AS block_id, b.source_block_id, b.page_id, p.title AS page_title,
           b.heading_path, b.heading_context, b.block_type, b.text, b.source_revision
    FROM blocks b
    JOIN pages p ON p.id = b.page_id AND p.workspace_id = b.workspace_id
    WHERE b.workspace_id = :workspace_id AND p.archived_at IS NULL
      AND b.id = ANY(:ids)
    """
).bindparams(bindparam("ids", type_=_UUID_ARRAY))

VALID_PAGES = text(
    """
    SELECT id FROM pages
    WHERE workspace_id = :workspace_id AND archived_at IS NULL AND id = ANY(:ids)
    """
).bindparams(bindparam("ids", type_=_UUID_ARRAY))

SET_SCAN = text(
    "SELECT set_config('hnsw.iterative_scan', 'relaxed_order', true), "
    "set_config('hnsw.ef_search', :ef_search, true)"
)
