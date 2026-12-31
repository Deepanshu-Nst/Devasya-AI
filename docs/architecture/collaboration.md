# Collaboration service (apps/collab)

Server side of real-time editing: Hocuspocus 4.11 + Yjs 13.6, Postgres persistence.
Binding contract: `m2-integration-contract.md` sections 1, 2, 3 and 5.

## Connection flow

1. **Upgrade (`onUpgrade`)**: the `Origin` header must be in `COLLAB_ALLOWED_ORIGINS`
   (default `http://localhost:3000`). A missing or unlisted Origin gets `403` and the socket is
   destroyed. Browsers always send Origin; non-browser clients must set one.
2. **Authenticate (`onAuthenticate`)**, in this order, failing closed on any error:
   1. Document name must match `^workspace/{uuid}/page/{uuid}$` (lowercase canonical UUIDs).
      Checked before any I/O. Anything else is rejected.
   2. JWT verification with `jose` (`src/jwt.ts`).
   3. One query as `devasya_collab` (`src/authorization.ts`) loads the page by id and left-joins
      the caller's membership. Access requires: the page exists, `pages.workspace_id` equals the
      workspace in the name, `archived_at IS NULL`, and a membership row.
   4. The returned context is `{ userId, workspaceId, pageId, role }`. It never contains the token.
3. **Load (`onLoadDocument`)** runs only after step 2, so no document state is exposed to an
   unauthorised connection.
4. Rejections send Hocuspocus's generic `permission-denied`. Details (category) go to logs only.

### JWT rules

| Check      | Rule                                                                                                                                                                                        |
| ---------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Signature  | `createRemoteJWKSet` (10 min cache, 30 s cooldown, 5 s timeout) from `SUPABASE_JWKS_URL`. `kid` is required for asymmetric tokens.                                                          |
| Algorithms | Allow-list `SUPABASE_JWT_ALGORITHMS` (default `ES256,RS256`). `none` is never accepted. HS256 only when `SUPABASE_JWT_LEGACY_SECRET` is set.                                                |
| Claims     | `iss` = `SUPABASE_JWT_ISSUER` (default `${SUPABASE_URL}/auth/v1`), `aud` = `SUPABASE_JWT_AUDIENCE`, `exp` required, `nbf` and `iat` validated, leeway 10 s, `sub` canonical lowercase UUID. |
| Identity   | `role` must be `authenticated`. `is_anonymous: true`, `anon` and `service_role` are rejected.                                                                                               |

Tests inject a local key resolver (`keyResolver` option); production always uses the remote JWKS.
Tokens are never logged or echoed. Error messages are empty; only a category is kept.

## Roles

`owner` and `editor` get a read-write connection. `viewer` gets a read-only connection:
`onAuthenticate` sets `connectionConfig.readOnly = true`, and Hocuspocus 4 then drops Yjs
`Update` and `SyncStep2` messages from that connection, answering with a negative sync status.
The client learns it through the `authenticated` message (`authorizedScope: "readonly"`).
Tests verify the live document, other clients, and `page_documents` (bytes and `version`) are
unchanged after a viewer edit.

Limit: the token and membership are checked when a document connection is established. A
revoked membership or an expiring token does not close an already open connection. The provider
reconnects with a fresh token, which is then re-checked.

## Persistence

`src/persistence.ts` implements `DocumentStore` on Postgres (`pg` pool, role `devasya_collab`).
No `@hocuspocus/extension-database` is used; the `onLoadDocument` / `onStoreDocument` hooks are enough.

- **Load**: `SELECT yjs_state FROM page_documents WHERE page_id = $1 AND workspace_id = $2`.
  The bytes are returned from `onLoadDocument`, and Hocuspocus applies them with `Y.applyUpdate`.
  `NULL` is a new empty document. A missing row throws (pages always get a row at creation),
  and the client sees `permission-denied`.
- **Store**: `UPDATE page_documents SET yjs_state = $3, version = version + 1 WHERE page_id = $1
AND workspace_id = $2`; exactly one row must change. State is `Y.encodeStateAsUpdate(doc)`
  (bytea). JSON is never used.
- The store depends only on the verified document name. Store hooks also run after the last
  client has left and for server-side changes, when no connection context exists.
- **Debounce**: `COLLAB_STORE_DEBOUNCE_MS` (2000) and `COLLAB_STORE_MAX_DEBOUNCE_MS` (10000).
  `unloadImmediately` is true: the last client leaving stores at once.
- **Failures propagate.** The error is logged with the document name and error class only,
  reported to Sentry when configured, and rethrown as a sanitized `PersistenceFailedError`
  (Hocuspocus prints thrown errors with `console.error`; the original message may contain SQL
  details). Hocuspocus then keeps the document in memory. Because Hocuspocus would still unload
  such a document when its last client leaves, `beforeUnloadDocument` retries the store and vetoes
  the unload on failure. A 15 s timer calls `retryFailedStores()`, and the next update or shutdown retries too.
- **Shutdown**: SIGTERM/SIGINT call `Server.destroy()`, which closes connections, flushes every
  pending debounced store, waits until documents are unloaded, then the pool and Sentry are closed.

### Restart recovery

State lives only in Postgres. A new process loads `yjs_state` on first connection to a document,
so restarting loses at most the updates inside the debounce window if the process is killed
without a graceful shutdown (SIGKILL). Clients keep their local Yjs state and re-sync on reconnect.

## Configuration

See `apps/collab/.env.example` and `apps/collab/README.md`. `COLLAB_AUTH_MODE` defaults to
`supabase` when `SUPABASE_URL` is set and to `disabled` (rejects everything) otherwise.
Production (`COLLAB_ENV=production`) requires mode `supabase`, an `https` `SUPABASE_URL`,
`https` allowed origins and `COLLAB_DATABASE_URL`; otherwise startup fails.

## Live authorization (M2.1)

Authorization holds for the whole life of a connection, not only at connect time. Code:
`apps/collab/src/access/`. Contract: `m3-integration-contract.md` section 2.

**Lease.** The JWT verifier returns `exp`. A token that is already expired at connect time is
refused. Otherwise the `connected` hook registers the connection (user, workspace, page, socket)
and arms a timer that ends at `exp`. When it fires the connection is closed server-side. The
`beforeHandleMessage` hook is a second guard: it rejects every message once the lease is over or
the access layer has closed the connection, so no update is applied after expiry (queued messages
included). Clients reconnect with a fresh token (the web provider's `token` is a function).

**Closing.** `Connection.close()` detaches the document connection (no more updates in or out),
then the WebSocket is closed with code 4401 / `Unauthorized`. The reason sent to clients is
always generic. Closing twice is a no-op, so duplicate notifications and overlapping sweeps are
harmless. The registry entry and lease timer are removed at close and on `onDisconnect`.

**Listener.** A dedicated `pg.Client` (role `devasya_collab`, `COLLAB_DATABASE_URL`) runs
`LISTEN devasya_access`. `membership` update/delete closes every connection of that user in that
workspace (a role change always closes; the reconnect re-runs `onAuthenticate`, so a demoted editor
comes back read-only). `page` archived closes every connection to that page. New connections are
refused by the existing database check. On error or disconnect the listener reconnects with
exponential backoff and equal jitter (500 ms doubling to 30 s). After every successful re-LISTEN
all live connections are re-authorised, because notifications sent in the gap are lost. An
unparseable notification also triggers a full re-check.

**Sweep.** Every `COLLAB_AUTHZ_RECHECK_MS` all live connections are re-checked with one batched
query per 500 distinct (page, user) pairs (`unnest` join on `pages` and `memberships`; no query
per socket). A connection is closed when the page is gone, moved, or archived, the membership is
gone, or the role differs from the one the connection was authorised with. A new connection is
also re-checked once right after it registers, which closes the window between its authentication
query and its registration.

**Fail closed.** A re-check that errors or exceeds 10 s counts as failed. Connections keep their
last successful check time; those older than `COLLAB_AUTHZ_MAX_STALENESS_MS` are closed, checked
on every sweep and on a faster staleness timer. A hung database therefore cannot keep a
connection alive past the window. Restart: leases and the registry live in memory only, so every
reconnect re-runs full authentication.

**Hygiene and health.** Lease timers, the sweep and staleness timers, and the listener are cleared
on disconnect and on server destroy. `GET /ready` adds `access`: `sessions`, `listener`
(`state`: `disabled|stopped|connecting|listening|backoff`, `connects`, `failures`), the last sweep
success/failure time, and close counts per category. It contains no secrets, and readiness stays
200 while the listener is down (the sweep and staleness bound still apply). Logs carry
identifiers and categories only (`connection closed by access control` with `reason`).

| Variable                        | Default               | Meaning                                                  |
| ------------------------------- | --------------------- | -------------------------------------------------------- |
| `COLLAB_AUTHZ_RECHECK_MS`       | 30000                 | sweep interval                                           |
| `COLLAB_AUTHZ_MAX_STALENESS_MS` | 60000                 | max age of the last successful check; must be >= recheck |
| `COLLAB_LISTENER_ENABLED`       | true in supabase mode | LISTEN on/off; production requires it                    |

## Observability

- JSON lines on stdout: `connection opened`, `connection authenticated` (user id, role),
  `connection rejected` (category such as `invalid_signature`, `token_expired`, `not_authorised`,
  `origin_not_allowed`), `connection closed`, `document load failed`, `document store failed`.
- No tokens, headers or document content are logged.
- `@sentry/node` is initialised only when `COLLAB_SENTRY_DSN` is set. Default integrations are
  off, and `beforeSend` removes request, user, extra, contexts and breadcrumbs and reduces
  exception messages to the class name. Tags: operation, document name.
- `GET /health` is unchanged. `GET /ready` returns `200 {"status":"ready","access":{...}}` when the
  pool answers `SELECT 1` (see Live authorization), otherwise `503 {"status":"unavailable"}`; it returns 404 when no database is configured.

## Client (apps/web)

Implemented in `apps/web/src/features/editor/`; rendered by `/pages/[pageId]` through
`next/dynamic` with `ssr: false`.

- **One Y.Doc per user, workspace and page.** The component is keyed by the document name,
  so switching pages destroys the provider, the IndexedDB binding, the editor and the
  Y.Doc. Nothing leaks between pages.
- **Offline first.** `y-indexeddb` (`devasya-doc:{userId}:{workspaceId}:{pageId}`) is
  attached to the Y.Doc before the `HocuspocusProvider` connects. Local edits made while
  offline survive a reload and merge through the CRDT on reconnect.
  `clearOfflineDocuments()` deletes every `devasya-doc:` database; the shell calls it on
  sign-out and when the signed-in user changes.
- **Authentication.** The provider's `token` option is an abortable async getter that
  returns the current Supabase access token. The client validates the document name
  against the contract regex and the page/workspace ids before connecting.
- **BlockNote.** `useCreateBlockNote(withCollaboration({ collaboration: { provider:
{ awareness }, fragment: doc.getXmlFragment("document-store"), user } }))`
  (`@blocknote/core/yjs`; BlockNote 0.58 moved collaboration out of the editor options).
  The Y.Doc is the only content state: no initial content, no JSON copy, no save timers.
- **Editing gate.** Read-only until the provider is authenticated and has synced once;
  viewers (`can_edit = false`) stay read-only, and the server enforces it as well. After
  the first sync, editing stays available while disconnected so offline edits work.
- **Sync status** is a pure state machine over provider events (`sync-state.ts`):
  connecting, connected, saving (`unsyncedChanges > 0`), synced, reconnecting, offline,
  error ("No access" on `permission-denied`). A `beforeunload` warning fires while
  changes are unsynced.
- **Presence.** Awareness `user = { id, name, color }`, color hashed from the user id.
  An avatar stack lists other people on the page (deduplicated by user id, excluding the
  current user), and BlockNote draws remote cursors with name labels. Presence is never
  stored.
- **CSP.** Mantine, Tiptap and BlockNote's placeholder plugin inject `<style>` elements at
  runtime. The editor passes the per-request nonce (`readCspNonce()`) to a wrapping
  `MantineProvider` (`getStyleNonce`) and to Tiptap (`injectNonce`), so the strict
  `style-src-elem` policy blocks nothing (checked in `e2e/security.spec.ts`).

### Verified in the browser (Playwright, `e2e/collaboration.spec.ts`)

- Typed content reaches `synced`, survives a reload, and appears in a second independent
  browser session; edits flow both ways.
- Offline (`context.setOffline(true)`): the status leaves `synced`, the edit stays local,
  the other session does not see it; after reconnecting it syncs and appears exactly once
  in both sessions.
- User B opening user A's page URL gets "Page not found" and no editor mounts.
- Restart recovery (manual coordinator run, 2026-12-18): content written in one browser,
  collab server stopped with SIGTERM, a new process started, then a fresh browser
  context (no IndexedDB copy) loaded the page and showed the content. The stored
  `page_documents.yjs_state` was 241 bytes, not parseable as JSON, and restored with
  `Y.applyUpdate` to a fragment containing the typed text.
