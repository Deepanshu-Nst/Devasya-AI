# Hybrid retrieval

Implements contract section 6. Code: `devasya_api.retrieval` (`service.py`, `sql.py`,
`rrf.py`), `devasya_api.domain.search`, `devasya_api.api.v1.search`.

```python
await retrieve(session, user_id=..., workspace_id=..., query=..., top_k=...,
               page_ids=None, mode="hybrid", rerank=True,
               embedder=None, reranker=None, settings=None)
```

`embedder`, `reranker` and `settings` are additions to the contract signature (providers
are not global). The API passes `app.state.embedder` / `app.state.reranker`; `None` means
disabled.

## Stages

1. **Checks.** Query 1..500 characters (non-blank), `top_k` 1..50, `page_ids` at most 50
   (422 otherwise). Membership is checked first (non-members: 404). Everything after runs
   under `asyncio.timeout(RETRIEVAL_TIMEOUT_SECONDS)` (504 `retrieval_timeout`).
2. **page_ids.** Validated in one query: every id must be a live (non-archived) page of the
   workspace, else 422 `invalid_page_ids`. Foreign, unknown and archived ids give the same
   response. The filter is also applied inside the lexical and semantic SQL.
3. **Lexical.** The query is stemmed with `to_tsvector('english', q)`; its lexemes (at most 32) are OR-ed into a tsquery (rebuilt with the `simple` configuration so stems are not
   stemmed twice). AND semantics (`websearch_to_tsquery`, the first implementation) matched
   only 0.45 candidates per natural-language eval query; with OR, lexical nDCG@10 rose from
   0.265 to 0.664. Cover-density ranking still puts blocks with more and closer terms first.
   Matched against `blocks.search_vector` (GIN) plus page title matches (`pages.title_search`, a page is represented by its first
   non-empty block). Both use `ts_rank_cd(..., 32)` (0..1 scale); a block keeps its larger
   score. Top `RETRIEVAL_LEXICAL_CANDIDATES`. A stop-word-only query yields a NULL
   tsquery and no rows, not an error.
4. **Semantic.** Query vector from the embedder (query instruction applied, LRU cached),
   cosine distance `<=>` over `block_embeddings` for `model_key = settings.embedding_model_key`
   and `e.source_revision = b.source_revision` (stale vectors ignored), top
   `RETRIEVAL_SEMANTIC_CANDIDATES`.
5. **RRF.** `score = sum(1 / (k + rank))`, `k = RETRIEVAL_RRF_K` (60), 1-based ranks, ties
   broken by block id. Pure function, unit-tested (`tests/unit/test_rrf_fusion.py`).
6. **Candidate rows.** One query fetches text, headings and page title for all selected ids.
7. **Rerank.** The top `RETRIEVAL_RERANK_CANDIDATES` fused candidates are scored by the
   Cross-Encoder on `"{title}\n{heading_context}\n{text}"` (cut at 2000 characters);
   sorted by (score desc, rrf desc, block id). Candidates beyond that keep fused order
   after them. A reranker failure is logged and the fused order is kept
   (`reranked=false`).

Degradation: with no embedder (or a failing one) `hybrid` returns lexical results with
`semantic_available=false`; `mode=semantic` returns 503 `semantic_search_unavailable`.

## Why `english`

The generated columns (`search_vector`, `title_search`) use the `english` configuration:
stemming and stop words suit the English-only embedding model and content. Other languages
still match literally but without stemming. A different configuration needs a migration
(generated columns and indexes).

## pgvector index and iterative scans

`ix_block_embeddings_hnsw` (HNSW, `vector_cosine_ops`, m=16, ef_construction=64) is global,
while every query filters by workspace, model and page state, which can leave an ANN scan
with too few rows. Each retrieval therefore runs `set_config('hnsw.iterative_scan',
'relaxed_order', true)` (equivalent to `SET LOCAL`, gone at transaction end) and
`hnsw.ef_search = min(1000, max(100, 2 * candidates))`. Iterative scans can return rows
slightly out of order, so the ANN query sits in a `MATERIALIZED` CTE and is re-sorted by
distance. Small tables use sequential scans, which are exact.

## Security

- Every statement has `workspace_id = :workspace_id` and joins `pages` with
  `archived_at IS NULL`, in addition to row level security (`devasya_app`, member policies
  on blocks, pages and embeddings).
- The workspace id comes from the URL path, never the body (`extra="forbid"`).
- Cross-workspace probes (other workspace id, foreign page ids or block ids) return 404 or
  422 identical to nonexistent resources.
- Revoked membership gives 404 on the next request (membership is read in the same
  transaction as the search).
- Logs carry counts, mode and timings only; no query or block text.

## Limits

Query 500 characters; `top_k` 50; `page_ids` 50; lexical/semantic candidates 50 each
(max 200); rerank candidates 30 (max 100, the reranker accepts at most 200 pairs);
excerpt in the API response 300 characters (ellipsis counts); timeout 15 s default. About
six SQL statements per request regardless of result count (no N+1).
