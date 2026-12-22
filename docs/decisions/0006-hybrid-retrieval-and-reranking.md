# ADR 0006: Hybrid retrieval, reranking and grounded answers

Status: accepted (M3)

## Context

The product spec asks for hybrid search (Postgres full-text + pgvector, reciprocal rank
fusion) with a Cross-Encoder reranker, answers that cite their notes, a confidence level,
and honest "I don't know" answers. Retrieval must never cross workspace boundaries.

## Decision

1. **Both retrievers in PostgreSQL, under RLS.** Lexical: `blocks.search_vector` (GIN,
   `english` configuration, heading context weighted B) plus page-title matches. The query
   is stemmed and its lexemes are OR-ed; cover-density ranking rewards blocks containing
   more terms. Semantic: cosine distance on `block_embeddings` (HNSW, `m=16`,
   `ef_construction=64`) with `hnsw.iterative_scan = relaxed_order` so workspace filters do
   not starve results. Every statement filters the workspace explicitly and excludes
   archived pages, in addition to RLS.
2. **Reciprocal Rank Fusion, k = 60.** Scores of the two retrievers are not comparable, so
   only ranks are fused; individual ranks are kept for diagnostics. Deterministic ties.
3. **Cross-Encoder reranking of a bounded set.** cross-encoder/ms-marco-MiniLM-L-6-v2
   (pinned) scores the top 30 fused candidates. bge-reranker-base was measured as well and
   was slower without being better on the eval set.
4. **Grounded generation with validated citations.** Evidence is labelled S1..Sn and placed
   in the user message as escaped, explicitly untrusted blocks; instructions live only in
   the system message. Only cited labels that were supplied become citations; others are
   stripped and counted. When no evidence clears the rerank threshold
   (`ASK_MIN_RERANK_SCORE`, -4.0), the LLM is not called and the answer says the workspace
   does not contain the information.
5. **One OpenAI-compatible provider client** for OpenAI, Groq, Gemini and compatible
   servers, configured by environment; disabled by default (503 `llm_not_configured`).

## Evidence (synthetic `workspace-eval` v1.0.0, 147 scored queries, CPU)

nDCG@10 after the OR-query change: lexical 0.664,
semantic 0.788, hybrid RRF 0.764, hybrid + rerank 0.869 (final run `retrieval-20261218T190128Z`). Hybrid vs semantic is not
significant (95 % CI of the difference includes 0); rerank vs hybrid is (+0.105,
CI [+0.069, +0.141]). An earlier run with AND-semantics lexical queries scored lexical
0.265 because natural-language questions rarely match every term. See
[ml-evaluation.md](../architecture/ml-evaluation.md) for all tables and the final numbers.

## Alternatives considered

- **Semantic only.** It matches hybrid on this synthetic set, but lexical matching is kept
  for exact identifiers, names and rare terms that small bi-encoders handle poorly, and as
  a degraded mode when the embedder is down. Revisit with real usage data.
- **Weighted score sum.** Rejected: requires score calibration between BM25-like and cosine
  scores.
- **External vector database.** Rejected: pgvector keeps RLS, transactions and backups in
  one place at the expected scale.
- **LLM-as-reranker.** Rejected for latency/cost; would also send more workspace text to the
  provider.

## Consequences

- Reranking dominates query latency on CPU (hundreds of ms for 30 pairs); it is bounded and
  can be disabled per request.
- The synthetic evaluation set is small and written by the team; conclusions must be
  re-checked against real (consented) data.
