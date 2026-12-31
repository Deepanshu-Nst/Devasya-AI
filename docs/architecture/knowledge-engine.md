# Knowledge engine (M3)

How workspace pages become searchable, citable knowledge. The shared contract is
[m3-integration-contract.md](m3-integration-contract.md); each stage has its own document.

```
BlockNote editor ──Yjs──▶ Hocuspocus (apps/collab)
                              │ one transaction (devasya_collab):
                              │   page_documents.yjs_state + version+1   (canonical)
                              │   blocks projection (diff)                (derived)
                              │   page_index_status = pending
                              │   outbox: page.projection.updated
                              ▼
                     outbox relay ──▶ ARQ worker (devasya_worker)
                              │   bge-small embeddings (content-hash skip, revision guard)
                              │   page_index_status = indexed | failed
                              ▼
 POST /search, POST /ask (devasya_app, RLS)
   lexical  (blocks.search_vector GIN + pages.title_search)  ─┐
   semantic (block_embeddings HNSW, same model_key, same rev) ─┤ RRF (k=60)
                                                              ▼
                                     Cross-Encoder rerank (top 30)
                                                              ▼
                          evidence S1..Sn ─▶ LLM ─▶ citation validation ─▶ messages/citations
```

| Stage                                                  | Where                                                     | Document                                                         |
| ------------------------------------------------------ | --------------------------------------------------------- | ---------------------------------------------------------------- |
| Projection of the canonical Yjs document into `blocks` | `apps/collab/src/projection`, `persistence.ts`            | [block-projection.md](block-projection.md)                       |
| Indexing (outbox → ARQ → embeddings, status)           | `devasya_api.workers.indexing`, `devasya_api.knowledge`   | [embedding-and-indexing.md](embedding-and-indexing.md)           |
| Hybrid retrieval and RRF                               | `devasya_api.retrieval`                                   | [hybrid-retrieval.md](hybrid-retrieval.md)                       |
| Cross-Encoder reranking                                | `devasya_ml.reranking`, `devasya_api.knowledge.providers` | [reranking.md](reranking.md)                                     |
| Grounded answers and citations                         | `devasya_api.ask`, `devasya_api.llm`                      | [grounded-answer-generation.md](grounded-answer-generation.md)   |
| Conversations                                          | `devasya_api.services.conversations`                      | [conversations-and-citations.md](conversations-and-citations.md) |
| Evaluation and benchmarks                              | `ml/`, `devasya_api.evaluation`                           | [ml-evaluation.md](ml-evaluation.md)                             |

## Invariants

1. **Yjs is canonical.** `blocks` is always derivable from `page_documents.yjs_state`
   (`make projection-rebuild WORKSPACE=…`); nothing writes the editor document from it.
2. **Every derived row names its source revision.** Blocks carry the revision at which they
   last changed; embeddings carry the block revision they were computed from, and semantic
   search uses only embeddings whose revision equals the block's current revision.
3. **Monotonic revisions, no stale overwrite.** `page_documents.version` increments in the
   same transaction as the projection. Embedding upserts never replace a row with an older
   `source_revision`; an indexing job that finds a newer projection writes nothing.
4. **Idempotent, recoverable processing.** Outbox receipts make re-delivery a no-op; failed
   jobs retry with backoff and dead-letter, and the page is then `failed`, never `indexed`.
5. **Authorisation inside the query.** Retrieval runs as `devasya_app` under RLS with an
   explicit workspace filter and archived-page exclusion in every statement. Nothing reaches
   the LLM that the caller could not read.
6. **Retrieved text is untrusted data.** It is escaped into evidence blocks in the user
   message, never into the system prompt; citations are accepted only for supplied labels.
7. **No content in telemetry.** Logs, spans, outbox payloads and status rows hold
   identifiers, counts, timings and error classes only.

## Roles

| Role             | Knowledge-engine privileges                                                                                   |
| ---------------- | ------------------------------------------------------------------------------------------------------------- |
| `devasya_collab` | write `blocks`, `page_index_status`; insert `page.projection.updated` events                                  |
| `devasya_worker` | read block text and page titles; write `block_embeddings`, `page_index_status`; insert `page.index.requested` |
| `devasya_app`    | read `blocks`, `block_embeddings`, `page_index_status` (members); own conversations only                      |

The full grant matrix is asserted by `tests/integration/test_role_audit.py` (`make db-audit`).

## Operations

```sh
make dev-collab dev-worker dev-api          # projection, indexing, retrieval
make index-health [WORKSPACE=<uuid>]        # status counts, oldest pending, dead letters
make projection-rebuild WORKSPACE=<uuid> [PAGE=<uuid>]
make index-rebuild WORKSPACE=<uuid> [PAGE=<uuid>]
make dead-letters [LIMIT=50]
make ai-evaluation                          # ablations on the synthetic eval set
```

Rebuild commands require an explicit workspace; they never delete data from other
workspaces and never touch the canonical Yjs state.
