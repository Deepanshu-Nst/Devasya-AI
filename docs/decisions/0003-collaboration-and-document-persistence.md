# ADR 0003: Collaboration and document persistence

Status: accepted (M2, 2026-12-18)

## Context

Pages are edited in BlockNote by several clients at once and offline. M1 fixed the
transport (Hocuspocus 4 + Yjs) and a binary `DocumentStore` boundary. M2 must decide what
is canonical, where it is stored, and how blocks relate to it.

## Decision

1. **The Yjs document is the canonical page content.** One Y.Doc per page, BlockNote bound
   to the XML fragment `document-store` through its official collaboration option.
2. **Persist native Yjs binary in Postgres.** `page_documents.yjs_state bytea` holds
   `Y.encodeStateAsUpdate(doc)` and is restored with `Y.applyUpdate`. It is never JSON,
   HTML or Markdown, and never rebuilt from BlockNote JSON. `version` increments on every
   store. A check constraint bounds the size (2 bytes to 32 MiB).
3. **Hocuspocus hooks, not a separate persistence service.** `onLoadDocument` loads the
   state and `onStoreDocument` (debounced by Hocuspocus) writes it, keyed by the verified
   `(workspace_id, page_id)` pair from the page record, never by the client-supplied name
   alone. Store failures propagate; they are logged and reported, never swallowed.
   `destroy()` on shutdown flushes pending stores.
4. **Authorisation before any document state.** `onAuthenticate` verifies the JWT, parses
   the strict name `workspace/{uuid}/page/{uuid}`, loads the page, checks that its
   workspace matches the name, that it is not archived and that the user is a member.
   Viewers get a read-only connection.
5. **`blocks` is a rebuildable projection.** It indexes block structure for search and AI
   in later milestones. It is derived from the Yjs state by a background job keyed by
   `page_documents.version` (`source_revision`), never written by the editor and never
   read back into the editor. M2 creates the table with RLS but does not populate it.
6. **Offline edits live in IndexedDB per user, workspace and page**
   (`devasya-doc:{userId}:{workspaceId}:{pageId}`) and merge through the CRDT on reconnect.
   The cache is deleted on sign-out and when the signed-in user changes.
7. **Presence is ephemeral.** Yjs awareness carries `{id, name, color}`; nothing about
   presence is stored.

## Alternatives considered

- **Dual-write BlockNote JSON and Yjs.** Two sources of truth diverge under concurrent
  edits; rejected.
- **Store incremental updates in an append-only table.** Better write amplification for
  very large documents, but needs compaction. Full-state snapshots with a size bound are
  simpler for M2; the boundary allows switching later.
- **`@hocuspocus/extension-database`.** Equivalent to the two hooks; the hooks keep
  authorisation context and error handling explicit.

## Consequences

- Each store rewrites the whole state. Debouncing keeps this bounded; very large pages may
  later need incremental updates plus compaction.
- The collab service needs its own database role (`devasya_collab`) with access to
  identifiers and document state only (ADR 0002).
- Search and AI features must wait for the block projection job (M3+).
