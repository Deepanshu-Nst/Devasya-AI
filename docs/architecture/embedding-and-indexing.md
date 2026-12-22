# Embedding and indexing

Implements contract section 5 of [m3-integration-contract.md](m3-integration-contract.md).
Code: `devasya_api.knowledge` (providers, text), `devasya_api.workers.indexing` (handler),
`devasya_api.cli.index` (operations).

## Model

| Item               | Value                                                                                                |
| ------------------ | ---------------------------------------------------------------------------------------------------- |
| Model              | `BAAI/bge-small-en-v1.5` (33M parameters, MIT licence)                                               |
| Revision           | `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a` (pinned; model key `BAAI/bge-small-en-v1.5@5c38ec7c405e`) |
| Dimension / metric | 384, cosine (vectors are L2-normalised; `vector_cosine_ops` HNSW index)                              |
| Query instruction  | `Represent this sentence for searching relevant passages: ` (queries only)                           |
| Max sequence       | 512 tokens; embedding input is also capped at 4000 characters                                        |

Why: small enough for CPU-only workers, strong English retrieval quality for its size, and a
permissive licence. The fixed 384-dimension column is the cost: a model with another
dimension needs a new migration.

Measured on the development machine (Apple CPU, `device=cpu`, torch 2.x): model load about
8 s the first time in a process (page cache warm), 32 short passages in about 0.27 s, one
query in about 12 ms, resident memory about 320 MB after the bi-encoder and about 460 MB
with the cross-encoder also loaded. Numbers are indicative, not a benchmark.

## Providers

`EMBEDDING_PROVIDER=local|hash|disabled`, `RERANKER_PROVIDER=local|disabled`.

- `local` wraps `devasya_ml` `BiEncoder` / `CrossEncoderReranker`. Inference always runs in
  `asyncio.to_thread` behind a semaphore of `EMBEDDING_MAX_CONCURRENCY` (default 1), never on
  the event loop. Device comes from `EMBEDDING_DEVICE` / `RERANKER_DEVICE` (`auto` prefers
  CUDA, then MPS, then CPU). The API builds providers without loading weights and then warms them
  in a background task after startup (`MODEL_WARMUP=true`, the default), so neither startup
  nor readiness waits for torch, and the first search or Ask does not pay the model load.
  The worker loads the model at startup.
- `hash` is a deterministic feature-hashing test double (384-d, L2-normalised, model key
  `hash-test-double@v1`). Settings validation refuses it outside development and test.
- `disabled` builds no provider. Semantic search and rerank report themselves unavailable.
  Zero vectors are never produced: every vector is checked for count, dimension (both the
  model's and the database column's), finiteness and non-zero norm, and a failure raises
  `EmbeddingDimensionError` without any text in the message.
- Query embeddings are cached in a 1024-entry LRU keyed by `(model_key, query)` only.

## Pipeline

1. Collab writes `blocks`, upserts `page_index_status` (`pending`) and inserts
   `page.projection.updated` in one transaction.
2. The outbox relay enqueues an ARQ job; `process_outbox_event` runs the handler in the
   event's transaction (handles `page.projection.updated`, `page.index.requested`, and
   `page.updated` when `title` changed).
3. Handler, per page:
   - Read page title/archived flag, the status row (no lock), blocks and existing
     embeddings for the model key.
   - Input per block: `"{title}\n{heading_context}\n{text}"` with empty parts dropped;
     blocks with empty text get no embedding. `content_hash = sha256(input)`.
   - Unchanged hash: no inference; only `source_revision` is moved to the block's current
     value. Changed or new: embedded in batches of `EMBEDDING_BATCH_SIZE`.
   - **No lock is held during inference.** Then the status row is locked `FOR UPDATE`
     for a short write phase and `projected_revision` is compared with the value read at
     the start. If a newer projection landed meanwhile, nothing is written (outcome
     `superseded`); the newer event, written by collab in the same transaction as the
     projection, indexes it. Otherwise: upsert with
     `WHERE block_embeddings.source_revision <= EXCLUDED.source_revision`, delete
     embeddings of removed or emptied blocks, set `status='indexed'`,
     `indexed_revision`, `embedding_model`, `embedded_count`, `indexed_at`.

## Idempotency and stale events

- Re-processing never duplicates rows: primary key `(block_id, model_key)`, upsert, hash skip.
- Duplicate delivery is absorbed by the outbox receipt; concurrent jobs for one page are
  serialised by the status lock in the write phase and the outbox row lock per event.
- `blocks` only holds the latest projection, so a stale event (older `revision`) indexes the
  latest blocks. A projection event whose revision is already indexed for this model is a
  no-op (`already_current`).
- The source-revision guard means an older write can never replace a newer embedding.
- Archived pages are acknowledged without embedding (status unchanged). Pages without a
  status row (never projected) are acknowledged as `not_projected`.
- With `EMBEDDING_PROVIDER=disabled` events are acknowledged and the page stays `pending`;
  re-queue with `cli.index rebuild` after enabling a provider.

## Failure states

Any exception inside indexing is wrapped so only the exception **class** survives (provider
errors can echo input). The transaction rolls back (no partial page). The existing
retry/dead-letter flow applies (`OUTBOX_MAX_ATTEMPTS`, exponential backoff). In a second
transaction `workers/jobs.py` records `attempts` and `last_error` (class name) on
`page_index_status`; once dead-lettered, `status='failed'`, `failed_stage='embedding'`.
`status` is never `indexed` after a failure.

## Privacy

Logs and span attributes (`indexing.page`) carry identifiers, counts and timings only:
blocks, embedded, skipped, deleted, embed time, total time, queue age (now minus
`outbox_events.created_at`). No block text, titles or queries. Embedding runs in-process;
no text leaves the machine. Vectors are readable by `devasya_app` only through RLS
(members of the workspace) and only the columns granted in migration 0004.

## Migration implications

Rows are always filtered by `model_key`. Changing model, revision or query instruction
changes the key: run `cli.index rebuild` for each workspace (reason `rebuild`); old vectors
stay inert until removed. A different dimension needs a new migration (column type, check
constraint, HNSW index).

## Operations

```
uv run python -m devasya_api.cli.index rebuild --workspace <uuid> [--page <uuid>]
uv run python -m devasya_api.cli.index health [--workspace <uuid>]
uv run python -m devasya_api.cli.index dead-letters [--limit N]
```

Run as `devasya_worker`. `rebuild` requires an explicit workspace (never "all") and queues
`page.index.requested` for its non-archived pages. `health` prints counts per status, the
oldest pending age and dead-letter count. `dead-letters` prints event id, workspace, type,
error class, attempts. None print document text.
