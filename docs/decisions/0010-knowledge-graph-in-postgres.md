# 0010 Knowledge graph in PostgreSQL

Status: accepted (M7)

## Decision

The knowledge graph is a rebuildable projection of workspace pages stored in five PostgreSQL
tables (`kg_nodes`, `kg_edges`, `kg_evidence`, `kg_page_state`, `kg_merge_candidates`,
migration 0007) with the same row level security model as the blocks it is derived from. The
indexing worker extracts it incrementally per page; traversal is iterative SQL in the
caller's RLS transaction; analytics run on demand with `networkx` in a worker thread.

## Why

- No new database (contract principle 0). Tenant isolation, backups, migrations and the role
  audit already exist for PostgreSQL; a graph database would duplicate all of them and need
  its own tenant model.
- The graph is small per workspace (hundreds to a few thousand nodes). Bounded breadth-first
  traversal (depth <= `GRAPH_MAX_DEPTH`, <= `GRAPH_MAX_NODES`, `statement_timeout`) is a few
  indexed queries: the 34-question evaluation measured graph retrieval at p50 8-14 ms and
  p95 16-18 ms on the 45-page corpus (see graphrag.md).
- Every node and edge keeps evidence rows (page, block, snippet, method, version), so facts
  can be explained, retired when their evidence disappears, and deleted with their page
  (foreign-key cascade).
- `pg_trgm` (already installed) gives trigram entity resolution and entity linking; pgvector
  holds optional name embeddings for resolution.

## Choices and trade-offs

- Deterministic `heuristic-v1` extractor by default (no model, no quota); `GRAPH_EXTRACTOR=llm`
  adds schema-validated LLM relation extraction on top. Precision first: extracted facts are
  `inferred` until structure or a person confirms them, and they are never citations.
- Iterative queries instead of a recursive CTE: each hop is bounded and the node budget is
  enforced between hops, which a single recursive CTE cannot do without visiting more rows.
- `networkx` (pure Python, no native code) for PageRank, Louvain and neighbourhood
  similarity instead of re-implementing them in SQL; inputs are capped at 3,000 nodes and
  15,000 edges with a 5 s deadline.
- The graph is extracted inside the outbox job's transaction (a SAVEPOINT): a graph failure
  marks `kg_page_state.failed` and never fails or delays embedding.

## Consequences

- Graph quality is bounded by the pattern extractor; recall on free-form text is low (see
  knowledge-graph.md, evaluation). The LLM mode is the upgrade path and was not evaluated.
- The worker role reads `pages.parent_page_id` and `blocks.properties`/`depth` (granted in
  migration 0007) for structural parent/link edges; without the grants the extractor skips
  them (runtime privilege check).
- Very large workspaces would need incremental analytics instead of on-demand computation.
