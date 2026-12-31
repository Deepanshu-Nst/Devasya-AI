# M2.1 + M3 integration contract

Shared contract between `apps/web`, `apps/api`, `apps/collab` and `ml` for M2.1 (sharing and
live revocation) and M3 (knowledge engine and Ask). It extends
[m2-integration-contract.md](m2-integration-contract.md); everything there still holds. If a
section must change, change it here first.

Schema: migrations `0003_workspace_sharing` and `0004_knowledge_engine`
(`apps/api/migrations/versions/`). ORM models: `devasya_api.db.models`. Settings:
`devasya_api.core.config.Settings`.

## 1. Database roles (additions)

| Role              | Change                                                                                                                                                                                                                                                                   |
| ----------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `devasya_invites` | New NOLOGIN role. Owns `app_security.preview_invitation(bytea)` and `app_security.accept_invitation(bytea, text)` (SECURITY DEFINER).                                                                                                                                    |
| `devasya_authz`   | Also owns `app_security.shares_workspace(uuid)` (co-member profile visibility).                                                                                                                                                                                          |
| `devasya_app`     | Loses INSERT/UPDATE/DELETE on `blocks`. Gains: invitations (owners; never `token_hash` SELECT), read of `block_embeddings`/`page_index_status` (members), private conversations/messages/citations (creator only). Member role updates are limited to `editor`/`viewer`. |
| `devasya_collab`  | Writes `blocks` (projection), `page_index_status`, and may INSERT `outbox_events` only for `page.projection.updated` with `actor_user_id IS NULL`. May `LISTEN devasya_access`.                                                                                          |
| `devasya_worker`  | Reads block text/heading columns, page `id, workspace_id, title, archived_at`, `page_documents.version`; writes `block_embeddings` and `page_index_status`.                                                                                                              |

## 2. Access-change notifications (collab revocation)

Channel `devasya_access`, raised by row triggers, delivered **after commit** only. JSON text:

```json
{"type":"membership","op":"update"|"delete","workspace_id":"<uuid>","user_id":"<uuid>"}
{"type":"page","op":"archived","workspace_id":"<uuid>","page_id":"<uuid>"}
```

- `membership/update` fires only when `role` actually changed. `membership/delete` also fires
  for cascades (workspace deletion).
- Collab must close every live connection of `user_id` in `workspace_id` on a membership
  event, and every connection to `page_id` on a page event. Reconnects re-run
  `onAuthenticate` (fresh token + fresh DB role).
- The listener is a dedicated `pg.Client` (not a pool client). On listener error/disconnect
  collab reconnects with backoff and, once listening again, re-authorises **every** live
  connection (notifications sent while disconnected are lost). A periodic re-authorisation
  sweep (`COLLAB_AUTHZ_RECHECK_MS`, default 30000) is the fallback.
- While the database is unreachable, a re-check counts as failed: connections whose last
  successful authorisation is older than `COLLAB_AUTHZ_MAX_STALENESS_MS` (default 60000) are
  closed (fail closed).

Token expiry: the collab verifier returns `exp`; each connection gets a server-side lease
that ends at `exp` (+ at most the 10 s JWT leeway). Messages received after the lease ends are
rejected in `beforeHandleMessage`, and the connection is closed. Close reason sent to clients:
generic (`permission-denied`/`Unauthorized`); clients reconnect with a fresh token.

## 3. Members API (`/api/v1`, bearer required)

```
Member          { user_id, display_name|null, avatar_url|null, email|null, role, joined_at, is_current_user }
                  email is non-null only when the caller is an owner of the workspace.
Invitation      { id, email, role: "editor"|"viewer", status: "pending"|"expired"|"accepted"|"revoked",
                  invited_by, created_at, expires_at }
InvitationPreview { workspace_id, workspace_name, role, expires_at, status: "pending"|"expired"|"accepted"|"revoked" }
```

| Method & path                                                   | Who      | Body                                  | Response                                                                             |
| --------------------------------------------------------------- | -------- | ------------------------------------- | ------------------------------------------------------------------------------------ |
| `GET /workspaces/{workspace_id}/members`                        | members  | `?limit=1..200 (100)&cursor=`         | 200 `Paginated<Member>` ordered owner, editor, viewer, then `joined_at`, `user_id`   |
| `PATCH /workspaces/{workspace_id}/members/{user_id}`            | owners   | `{ role: "editor"\|"viewer" }`        | 200 `Member`                                                                         |
| `DELETE /workspaces/{workspace_id}/members/{user_id}`           | owners   |                                       | 204                                                                                  |
| `GET /workspaces/{workspace_id}/invitations`                    | owners   | `?limit&cursor`                       | 200 `Paginated<Invitation>` (open ones: pending + expired, newest first)             |
| `POST /workspaces/{workspace_id}/invitations`                   | owners   | `{ email, role: "editor"\|"viewer" }` | 201 `{ invitation: Invitation, invite_url }`; the token appears only here, only once |
| `DELETE /workspaces/{workspace_id}/invitations/{invitation_id}` | owners   |                                       | 204 (sets `revoked_at`; idempotent for already revoked)                              |
| `POST /invitations/preview`                                     | any user | `{ token }`                           | 200 `InvitationPreview`; unknown token 404 `invitation_not_found`                    |
| `POST /invitations/accept`                                      | any user | `{ token }`                           | 200 `{ status: "accepted"\|"already_member", workspace: WorkspaceSummary }`          |

Errors: non-members 404; non-owners 403 `forbidden`; role `owner` in PATCH body 422; target is
an owner (including the caller) 409 `owner_protected`; last owner 409 `last_owner`. Accept:
unknown token 404 `invitation_not_found`, expired 410 `invitation_expired`, revoked 410
`invitation_revoked`, used by someone else 404 `invitation_not_found`, e-mail mismatch 403
`invitation_email_mismatch`, e-mail not verified 403 `email_not_verified`, verification
service unavailable 503 `auth_unavailable`.

- Token: `secrets.token_urlsafe(32)`; DB stores `sha256(token)` (32 bytes). Re-inviting the same
  e-mail revokes the previous open invitation. TTL `INVITATION_TTL_HOURS` (default 168).
- `invite_url` = `{WEB_APP_URL}/invite#token=<token>`. The token is in the fragment so it never
  reaches server logs; the web page posts it in a JSON body.
- Verified e-mail: the API calls `GET {SUPABASE_URL}/auth/v1/user` with the caller's own bearer
  token and `apikey: SUPABASE_PUBLISHABLE_KEY`; requires `id == sub` and a non-null
  `email_confirmed_at`, and uses that `email` (lower-cased). Request bodies never carry an
  e-mail for acceptance. The E2E mock auth server implements this endpoint.
- Invitation tokens, token hashes and invite URLs are never logged.

## 4. Block projection (collab, in the store transaction)

Canonical source: the Yjs doc, fragment `document-store` (BlockNote). Per store, in **one**
PostgreSQL transaction as `devasya_collab`:

1. `UPDATE page_documents SET yjs_state=$state, version=version+1 WHERE page_id AND workspace_id RETURNING version` → `revision`.
2. Project the document (pure, deterministic function of the Y.Doc) and diff against the
   current `blocks` rows of the page: upsert changed rows (`source_revision = revision` for
   every inserted or changed row; unchanged rows keep their old `source_revision`), then
   delete rows that no longer exist.
3. Upsert `page_index_status` (`status='pending'`, `projected_revision=revision`,
   `block_count`, clear `failed_stage/last_error`).
4. Insert outbox event `page.projection.updated`, aggregate `page`, `actor_user_id` NULL,
   payload `{"page_id","revision","block_count","v":1}`.

If projection itself throws, the Yjs state and version are still committed (canonical data is
never lost because of a derived view), `page_index_status` becomes `status='failed'`,
`failed_stage='projection'`, `last_error=<error class>`, no event is written, and the error is
logged/reported. Infrastructure errors roll back everything and fail the store (Hocuspocus
retries).

Row mapping (`blocks`):

| Column            | Value                                                                                                                                                |
| ----------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------- |
| `id`              | UUIDv5(namespace `3d6f0a52-8c1e-4b7a-9f2d-6a1b0c9e7d44`, `"{page_id}:{source_block_id}"`)                                                            |
| `source_block_id` | BlockNote block id (`blockContainer` attr `id`). Duplicates within a doc: first keeps it, later ones become `"{id}~{n}"` (n = 2, 3, … in doc order). |
| `block_type`      | BlockNote type (`paragraph`, `heading`, `bulletListItem`, `numberedListItem`, `checkListItem`, `codeBlock`, `quote`, `table`, `image`, …)            |
| `parent_block_id` | `id` of the enclosing block (nested children) or NULL                                                                                                |
| `position`        | index among siblings (0-based)                                                                                                                       |
| `ordinal`         | document order, depth-first pre-order (0-based)                                                                                                      |
| `depth`           | nesting depth (0 = top level)                                                                                                                        |
| `text`            | inline text, NFKC, whitespace collapsed, trimmed, ≤ 20000 chars. Tables: cells joined with `\|`, rows with newline.                                  |
| `heading_path`    | texts of the section headings that contain the block (outermost first, each ≤ 200 chars, ≤ 16). A heading's own path excludes itself.                |
| `heading_context` | `heading_path` joined with `" / "`                                                                                                                   |
| `properties`      | `{ "props": {BlockNote props without defaults-only noise}, "links": [{"href","text"}], "marks": ["bold",…] }`                                        |
| `content_hash`    | sha256 of canonical JSON `[block_type, text, heading_context, properties, parent source id, position]`                                               |

Rebuild: `pnpm --filter @devasya/collab projection:rebuild -- --workspace <uuid> [--page <uuid>]`
locks `page_documents` (`SELECT … FOR UPDATE`), projects the stored state at its current
`version` (no version bump) and writes rows + status + event the same way. Scope is mandatory.

## 5. Indexing (ARQ worker, `devasya_worker`)

Event types and payloads (`v: 1`, identifiers only):

| Event                     | Producer               | Payload                                          |
| ------------------------- | ---------------------- | ------------------------------------------------ |
| `page.projection.updated` | collab store / rebuild | `{ page_id, revision, block_count }`             |
| `page.index.requested`    | reindex command        | `{ page_id, reason: "rebuild"\|"model_change" }` |

Handled by the indexing handler; `page.updated` (title change) also re-indexes the page.
`page.index.completed/failed` are not emitted: `page_index_status` is the observable state.

Indexing a page (one transaction, `page_index_status` row locked `FOR UPDATE`):

- Stale event (`revision` < `projected_revision`): index the latest projection instead (the
  blocks table only ever holds the latest projection); the later event becomes a cheap no-op.
- Archived page: skip embedding, acknowledge.
- Embedding input per block: `"{page_title}\n{heading_context}\n{text}"` (empty parts
  dropped). Blocks with empty `text` get no embedding.
- `block_embeddings.content_hash = sha256(input)`. Unchanged hash → no inference, only
  `source_revision` is bumped to the block's current `source_revision`.
- Upserts use `WHERE block_embeddings.source_revision <= EXCLUDED.source_revision`.
- Success: `status='indexed'`, `indexed_revision=projected_revision`, `embedding_model`,
  `embedded_count`, `indexed_at`.
- Failure: the transaction rolls back; a second transaction records `attempts`, `last_error`
  (class only) and `status='failed'` + `failed_stage='embedding'` once dead-lettered (until
  then `status` stays `pending`). Never `indexed` on failure.

Reindex: `make index-rebuild WORKSPACE=<uuid> [PAGE=<uuid>]` inserts `page.index.requested`
events for the scope (explicit scope required, never "all").

## 6. Retrieval (`devasya_api.retrieval`)

```python
async def retrieve(session: AsyncSession, *, user_id: UUID, workspace_id: UUID, query: str,
                   top_k: int, page_ids: Sequence[UUID] | None = None,
                   mode: Literal["hybrid","lexical","semantic"] = "hybrid",
                   rerank: bool = True) -> RetrievalResult
```

`session` is a tenant session (RLS context set). Membership is checked first (404 for
non-members). Every SQL statement filters `workspace_id = :workspace_id`, joins `pages` with
`archived_at IS NULL`, and runs under RLS.

- Lexical: OR of the query's `english`-stemmed lexemes over `blocks.search_vector` (GIN) plus page
  title matches (`pages.title_search`), top `RETRIEVAL_LEXICAL_CANDIDATES`.
- Semantic: query vector from the configured embedder (query instruction applied), cosine
  distance `<=>` over `block_embeddings` with `model_key = settings.embedding_model_key` and
  `e.source_revision = b.source_revision`, top `RETRIEVAL_SEMANTIC_CANDIDATES`, with
  `SET LOCAL hnsw.iterative_scan = relaxed_order`.
- RRF: `score = Σ 1 / (k + rank)` with `k = RETRIEVAL_RRF_K` (60), ranks 1-based, ties by
  `block_id`. Individual ranks kept for diagnostics.
- Rerank: top `RETRIEVAL_RERANK_CANDIDATES` fused candidates scored by the Cross-Encoder on
  `"{page_title}\n{heading_context}\n{text}"`; stable sort by (score desc, rrf desc, block_id).
- Embedder/reranker disabled: semantic/rerank stages are skipped and reported in diagnostics.

```
RetrievedBlock { block_id, source_block_id, page_id, page_title, heading_path, block_type, text,
                 source_revision, lexical_rank|None, semantic_rank|None, rrf_score, rerank_score|None, rank }
RetrievalResult { results: list[RetrievedBlock], lexical_candidates, semantic_candidates,
                  fused_candidates, reranked: bool, semantic_available: bool,
                  timings_ms: { lexical, semantic, embed_query, rerank, total } }
```

`POST /workspaces/{workspace_id}/search` body `{ query (1..500), top_k (1..50, default 10),
page_ids?: uuid[] (≤ 50), mode?, rerank? }` → 200

```
{ results: [{ rank, block_id, source_block_id, page_id, page_title, heading_path, block_type,
              excerpt (≤ 300 chars), source_revision,
              scores: { lexical_rank, semantic_rank, rrf, rerank },
              citation: { page_id, block_id, source_block_id, route } }],
  diagnostics: { lexical_candidates, semantic_candidates, fused_candidates, reranked,
                 semantic_available, timings_ms } }
```

`route` = `/pages/{page_id}?workspace={workspace_id}&block={source_block_id}` (block param
omitted when null).

## 7. Conversations and Ask

```
ConversationSummary { id, title, created_at, updated_at }
Citation  { ref: "S1", ordinal, page_id, block_id|null, source_block_id|null, source_revision,
            page_title, heading_path, excerpt, route, available: bool }
Message   { id, role: "user"|"assistant", content, status: "pending"|"streaming"|"completed"|"failed"|"cancelled",
            error_code|null, created_at, completed_at|null, citations: Citation[],
            metadata: { confidence?: "high"|"medium"|"low"|"none", insufficient_evidence?: bool,
                        rejected_citations?: int, retrieval?: {candidates, evidence} } }
```

| Method & path                                                       | Body / query                                                      | Response                                                                                              |
| ------------------------------------------------------------------- | ----------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------- |
| `GET /workspaces/{workspace_id}/conversations`                      | `?limit=1..100 (30)&cursor=`                                      | 200 `Paginated<ConversationSummary>` (newest `updated_at` first)                                      |
| `POST /workspaces/{workspace_id}/conversations`                     | `{ title?: str ≤ 200 }`                                           | 201 `ConversationSummary`                                                                             |
| `GET /workspaces/{workspace_id}/conversations/{conversation_id}`    |                                                                   | 200 `{ conversation: ConversationSummary, messages: Message[] }` (oldest first, ≤ 200)                |
| `DELETE /workspaces/{workspace_id}/conversations/{conversation_id}` |                                                                   | 204 (hard delete with messages and citations)                                                         |
| `POST /workspaces/{workspace_id}/ask`                               | `{ question: 1..ASK_MAX_QUESTION_CHARS, conversation_id?: uuid }` | SSE when `Accept: text/event-stream`, else 200 `{ conversation_id, user_message, assistant_message }` |

Conversations are visible only to their creator (RLS), and only while a member. Another
user's conversation id → 404.

Pre-stream errors are normal JSON errors: 401, 404, 422, 429 `rate_limited`
(`ASK_RATE_LIMIT_PER_MINUTE` per user, Redis; Redis failure → 503 `rate_limit_unavailable`),
503 `llm_not_configured` (no messages are created).

SSE events (`event: <name>` + `data: <json>`):

| Event          | Data                                                                         |
| -------------- | ---------------------------------------------------------------------------- |
| `conversation` | `{ conversation_id, user_message_id, assistant_message_id }` (first)         |
| `status`       | `{ stage: "retrieving"\|"reranking"\|"generating" }` (when the stage starts) |
| `retrieval`    | `{ candidates, evidence }`                                                   |
| `delta`        | `{ text }` (raw model text; may contain `[S#]` markers)                      |
| `done`         | `{ message: Message }` (final, validated; replaces the streamed text)        |
| `error`        | `{ code, message }` (terminal)                                               |

Rules:

- Evidence is labelled `S1..Sn` in rank order. The model cites `[S#]`. Any marker that is not
  in the supplied evidence is removed from the final text and counted in
  `metadata.rejected_citations`. Persisted citations are exactly the valid, cited labels.
- No evidence (or every rerank score < `ASK_MIN_RERANK_SCORE`) → no LLM call; the assistant
  message states the workspace does not contain enough information, `confidence: "none"`,
  `insufficient_evidence: true`.
- Client disconnect → assistant message `cancelled` (partial text kept, never `completed`).
  Generation error → `failed` with `error_code`. Only a fully generated and validated answer
  is `completed`.
- Prompts: system instructions in the system message only; question and evidence in the user
  message, evidence wrapped in `<evidence id="S1" page_title="…" section="…">…</evidence>`
  with `<`/`>` escaped inside, explicitly marked untrusted.
- Logs/traces never contain the question, evidence or answer text (lengths and counts only).

## 8. Evaluation dashboard

`GET /api/v1/evaluation/reports` → `{ reports: [{ run_id, created_at, dataset, dataset_version,
summary }] }`; `GET /api/v1/evaluation/reports/{run_id}` → the report JSON. Available only when
`EVAL_DASHBOARD_ENABLED=true` (rejected in production) **and** the caller's user id is in
`EVAL_DASHBOARD_USER_IDS`; otherwise 404. Reports are read from `EVAL_REPORTS_DIR` and contain
aggregate metrics and synthetic query ids only. Web route `/evaluation`.

## 9. Frontend

- Routes: `/settings/members` (members, invitations), `/invite` (accept; reads
  `#token=`), `/ask` and `/ask/[conversationId]`, `/search`, `/evaluation`.
- Citation navigation: `route` from the API. The page view reads `workspace` (switches the
  selected workspace when the user is a member) and `block` (scrolls to and highlights the
  BlockNote block with `data-id=<source_block_id>` once the document has synced).
- Query keys: `["user", userId, "workspace", workspaceId, "members"|"invitations"|"conversations"|…]`.
  Conversation content is cleared with the rest of the cache on sign-out/user change.
- SSE is read with `fetch` + `ReadableStream` (Authorization header), never `EventSource`.

## 10. Local test providers

| Provider                               | Port  | Where                                      |
| -------------------------------------- | ----- | ------------------------------------------ |
| Mock Supabase Auth (+ `/auth/v1/user`) | 54329 | `apps/web/e2e/support/mock-auth-server.ts` |
| Mock OpenAI-compatible LLM             | 54330 | `apps/web/e2e/support/mock-llm-server.ts`  |

Embeddings in E2E use the real local model (`EMBEDDING_PROVIDER=local`) when cached, or the
`hash` test double (`EMBEDDING_PROVIDER=hash`, development/test only). Reports always say which.
