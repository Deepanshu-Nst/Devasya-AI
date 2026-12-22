# Agent changesets

Contract: [m4-m5-integration-contract.md](m4-m5-integration-contract.md) (sections 3 and 4).
This file documents each part where it is implemented. The API sections are added by the
worker that owns them.

## Document service (collab)

Code: `apps/collab/src/internal/`. Tests: `apps/collab/tests/internal/`.

Collab applies approved changesets to the live Yjs document, so the editor, the stored state,
the `blocks` projection and the outbox all stay consistent. The API never writes
`page_documents` or `blocks`.

### Endpoints and authentication

`POST /internal/v1/documents/snapshot` and `POST /internal/v1/documents/apply`, on the normal
collab HTTP port (Hocuspocus `onRequest`). Without `COLLAB_INTERNAL_SECRET` (>= 32 characters)
every `/internal/v1/*` request falls through to the usual `404 {"error":"not_found"}`.

Checks, in this order (failures are `{"error":{"code","message"}}`):

1. `Content-Type: application/json` and a body of at most 1 MiB, else `400` / `413 payload_too_large`.
2. `Authorization: Bearer <HS256 JWT>`: `iss=devasya-api`, `aud=devasya-collab-internal`, `exp`,
   `iat`, `jti`, `sub`, and `exp <= iat + 60`, else `401 unauthorized` (one generic message; the
   reason is only logged as a category).
3. `body` claim equals the sha256 hex of the raw body bytes; `op` equals the route.
4. The body is parsed and validated (`400 invalid_request`); `user_id`, `workspace_id`, `page_id`
   must equal `sub`, `ws`, `page` (else `401`).
5. The `jti` is recorded in an in-memory cache for 120 s; a replay is `401`. It is claimed only
   after steps 1 to 4, so unauthenticated traffic cannot fill the cache.
6. Database authorization as `devasya_collab` (one query: the page in that workspace plus the
   caller's membership):

| Situation                                          | Result              |
| -------------------------------------------------- | ------------------- |
| page not in that workspace, or caller not a member | `404 not_found`     |
| apply by a `viewer`                                | `403 forbidden`     |
| apply on an archived page                          | `409 page_archived` |
| snapshot (any member, also archived pages)         | allowed             |

The replay cache is per process. With several collab instances behind a load balancer the
cache and the per-document lock below would have to move to shared storage.

### Snapshot

Opens the document with `openDirectConnection` (so unsaved live edits are included), reads the
BlockNote XML (`blockGroup > blockContainer{id} > content node > XmlText`, nested children in an
inner `blockGroup`) and returns `{revision, blocks[]}`. `revision` is `page_documents.version`.
Each block carries `block_id`, `type`, `text` (plain, hard breaks as `\n`), `props` (without
BlockNote defaults), `depth`, `parent_block_id`, `fingerprint` and `rich`.

- `rich` is true when the block has marks, links, embeds, a type outside the seven writable types,
  or text longer than 20000 characters. Rewriting the text of a rich block drops its inline
  formatting, so callers should treat it as read-only unless they accept that.
- The connection is released without storing, and the document is unloaded when nothing else
  uses it. A snapshot never changes `page_documents.version`.
- Blocks without an `id`, or with an id that occurs twice, are reported as `missing-N` / `id~N`
  and cannot be addressed by operations.

### Fingerprints

`sha256(canonical JSON {content, children})` over the block subtree, where `content` is the
hash of the content node (type, props without defaults, inline delta with marks and links) and
`children` the fingerprints of the child blocks. Any change inside the subtree changes it, an
unrelated block never does. Callers must treat it as opaque.

### Apply

The request is `{workspace_id, page_id, user_id, changeset_id, source_revision, operations}`.
`source_revision` is informational: a newer revision is not a conflict, a changed or missing
target block is. Operations are evaluated and applied in order.

1. Idempotency: if the Y.Map `devasya:changesets` has `changeset_id`, nothing is mutated and
   the response is `already_applied` with the recorded inverse. If that earlier apply never
   reached the database (store failed), the document is stored first.
2. Dry run on a scratch copy of the live document, in the same synchronous span as step 3, so
   no remote update can interleave. Every precondition is checked at the moment its operation
   runs, so later operations see the effect of earlier ones (an anchor inserted earlier is valid,
   a second edit of the same block with the old fingerprint is `changed`).
   Conflicts are collected for all operations that can be evaluated:
   `{index, block_id, reason}` with reason `missing`, `changed`, `anchor_missing`,
   `duplicate_id` or `invalid`. Any conflict returns `{status:"conflict", revision, conflicts}`
   and nothing is changed.
3. One Yjs `transact` through the direct connection applies the operations to the live
   document (so connected editors receive them) and writes
   `devasya:changesets[changeset_id] = {inverse}`.
4. `disconnect()` stores the document immediately through the normal `PostgresDocumentStore`
   path (version bump, projection, outbox `page.projection.updated`). Collab then reads
   `page_documents` back, checks that the stored state contains the changeset marker and
   returns `{status:"applied", revision, inverse_operations}` with the stored version.
   If the marker is missing the response is `500` and a retry with the same `changeset_id`
   persists it.

All work for one document runs under a per-document lock, so concurrent applies are
serialized and revisions increase.

Operations: `insert_blocks`, `update_block`, `delete_block` as in the contract, plus `restore`
(collab-generated only). Inserted blocks are written like BlockNote 0.58 writes them: all default
attributes (`backgroundColor`, `textColor`, `textAlignment`, `level` and `isToggleable` for
headings, `checked`, `language` for code), `hardBreak` nodes for `\n` outside code blocks. A
deleted last child also removes its (otherwise invalid) empty `blockGroup`.
`update_block` keeps the inline formatting when the text is unchanged (for example a type or prop
change only) and otherwise replaces the inline content with plain text. Only the seven contract
types can be inserted or updated. Any block can be deleted and restored.

### Inverse operations (undo)

`inverse_operations` is a list the API sends back unchanged as the operations of an undo
changeset (newest change first):

| Forward operation | Inverse                                                                                                |
| ----------------- | ------------------------------------------------------------------------------------------------------ |
| `insert_blocks`   | `delete_block` per inserted top-level block, with its fingerprint right after the insert               |
| `update_block`    | `{op:"restore", kind:"content", block_id, expected_content_fingerprint, data}`                         |
| `delete_block`    | `{op:"restore", kind:"subtree", block_id, after_block_id \| before_block_id \| parent_block_id, data}` |

`data` is base64 of a Yjs update of a temporary document that holds a clone of the removed
subtree (or replaced content node), so marks, links, props and children come back exactly. On
undo the nodes are decoded, validated (single `blockContainer` with unique ids, bounded depth)
and cloned into the document. The expected fingerprints describe the state right after the
forward operation, so an undo conflicts (`changed`) if the user edited those blocks afterwards,
and `duplicate_id` / `anchor_missing` if ids were reused or anchors were removed. The inverse of
an undo is again a valid changeset (redo).

### Verification

- `apps/collab/tests/internal/mutate.unit.test.ts`: fingerprints, operations, conflicts, exact
  XML round trips over the BlockNote fixtures, request schema.
- `apps/collab/tests/internal/internal.integration.test.ts` (real Postgres and a real
  `@hocuspocus/provider` client): authentication failures, authorization, snapshot, apply,
  idempotency, undo, undo conflict after a user edit, concurrent applies, live consistency.
- One-off check, not part of CI: documents produced by the service (inserts of every type with
  nesting, type change, delete, and their undo) were loaded into a mounted BlockNote 0.58 editor
  with `withCollaboration` in `apps/web` (jsdom). The editor read the expected blocks, props and
  text, accepted edits and inserts afterwards, and the undone document equalled the original
  editor view.

## Changeset API (API service)

Code: `services/changesets.py`, `api/v1/changesets.py`, `domain/changesets.py`,
`documents/{client,markdown,diff}.py`. Routes as in contract section 4.

- Propose (`propose(factory, Proposal)`): editor/owner only, idempotent per `idempotency_key`,
  stores operations, preview (from a collab snapshot for edits) and `source_revision`.
- Approve = apply in three short transactions (A: lock, role check, `approved`; B: page ops
  through `services.pages` in a savepoint; C: final status after the collab/external call).
  Collab down: 503 `document_service_unavailable`, status stays `approved`, retry allowed.
  Collab `conflict` -> `conflicted`; `page_archived` -> `failed`.
- Undo: compensating `revert` changeset (stored inverse ops), original -> `reverted`; collab
  conflict -> 409 `undo_conflict`. Page inverses: archive, rename back, move back, restore
  subtree (`pages.restore_subtree`, emits `page.updated`).
- Runs: when no other changeset of a run is draft/awaiting/approved, `agent_runs.resume_requested_at`
  is set and `on_run_decided(run_id)` is called after commit.
- Wiring: `app.state.changeset_service` (or `document_client`, `external_tool_executor`,
  `on_run_decided` on app state before the first request). External tool changesets need an
  executor, else 503 `external_tools_unavailable`; they are never retried.
- Responses never contain raw restore payloads (`public_operations`).
