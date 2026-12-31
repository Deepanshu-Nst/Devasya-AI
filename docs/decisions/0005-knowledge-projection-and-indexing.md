# ADR 0005: Knowledge projection and indexing

Status: accepted (M3)

## Context

Search and Ask need block-level text with stable identities and traceable revisions. The
canonical page content is a Yjs CRDT document in BlockNote's schema (ADR 0003). M2 created
an empty `blocks` table and a transactional outbox with an ARQ worker.

## Decision

1. **Project in the collab service, inside the store transaction.** The Node service already
   holds the live `Y.Doc` and the `yjs` runtime, so it decodes BlockNote's
   `document-store` XML fragment directly (blockGroup / blockContainer / content node /
   nested group) with a pure, deterministic function. Fixtures were generated with the
   installed BlockNote 0.58 and are compared against BlockNote's own `editor.document`.
   No Python Yjs decoder (unproven against real BlockNote documents) and no JSON export.
2. **One transaction for canonical state and derived state.** Yjs bytes, `version + 1`, the
   block diff (`source_revision` = new version for changed rows), `page_index_status` and the
   `page.projection.updated` outbox event commit together. A projection bug must not lose
   edits: if the projection function throws, the Yjs state and version still commit, the
   page is marked `failed/projection`, no event is written, and the error is reported.
   Infrastructure errors roll everything back and Hocuspocus retries the store.
3. **Stable identities.** `blocks.id = uuidv5(namespace, page_id:blocknote_id)`;
   `source_block_id` keeps BlockNote's id for navigation (`[data-id]`). Duplicate ids within
   a document are disambiguated deterministically.
4. **Embeddings in the existing outbox/ARQ pipeline.** The worker embeds
   `title / heading context / text` per block with BAAI/bge-small-en-v1.5 (pinned revision,
   384-d, cosine) into `block_embeddings` keyed by `(block_id, model_key)`. Unchanged inputs
   (sha256) are not re-embedded. Inference runs outside any row lock; the short write phase
   re-checks the projected revision and writes nothing if a newer projection exists.
   `page.index.completed/failed` events are not emitted: `page_index_status` is the
   observable state, so no extra event traffic exists without a consumer.
5. **Local inference by default.** Workspace text is not sent to external embedding APIs.
   A `hash` test double exists for development/test only (rejected by settings elsewhere).

## Alternatives considered

- **Project asynchronously in a worker from stored Yjs bytes.** Rejected: needs a Yjs
  decoder in the worker runtime, and a separate step can be overwritten by stale jobs; the
  transactional projection makes revision and blocks agree by construction.
- **Store BlockNote JSON beside Yjs.** Rejected in ADR 0003 (two sources of truth).
- **One table with a vector column on `blocks`.** Rejected: no clean model versioning, and
  a model change would rewrite the projection table.
- **OpenAI/other hosted embeddings.** Rejected as default for privacy and cost; the
  provider boundary allows adding one behind explicit configuration.

## Consequences

- Live saves pay the projection cost (bulk SQL, measured in the collab tests) inside the
  store transaction; very large documents make stores slower.
- A different embedding dimension requires a migration (new column/table and re-index).
- The worker role can now read block text and page titles (documented least-privilege
  change; asserted by the role audit).
