# M2 integration contract

The shared contract between `apps/web`, `apps/api` and `apps/collab` for Milestone 2.
Every service implements its side of this document. If a section must change, change it
here first.

## 1. Identity and JWTs

Supabase Auth issues the access token. All three services treat it the same way.

| Item             | Value                                                                                                                                |
| ---------------- | ------------------------------------------------------------------------------------------------------------------------------------ |
| Issuer (`iss`)   | `${SUPABASE_URL}/auth/v1` (overridable with `SUPABASE_JWT_ISSUER`)                                                                   |
| JWKS             | `${SUPABASE_URL}/auth/v1/.well-known/jwks.json` (overridable with `SUPABASE_JWKS_URL`)                                               |
| Audience (`aud`) | `authenticated` (`SUPABASE_JWT_AUDIENCE`)                                                                                            |
| Algorithms       | Asymmetric allow-list, default `ES256,RS256` (`SUPABASE_JWT_ALGORITHMS`)                                                             |
| Legacy HS256     | Only when `SUPABASE_JWT_LEGACY_SECRET` is set (server-only). Never the default.                                                      |
| `sub`            | Required. Canonical lowercase UUID. Becomes `users.id`.                                                                              |
| `role`           | Must equal `authenticated`. `anon`, `service_role` and anything else are rejected.                                                   |
| `is_anonymous`   | If `true`, reject (anonymous accounts get no workspace access in M2).                                                                |
| `exp`            | Required. Rejected when expired (leeway at most 10 s).                                                                               |
| `nbf`, `iat`     | Validated when present (`iat` must not be in the future beyond leeway).                                                              |
| `kid`            | Required for asymmetric tokens. Unknown `kid` triggers one rate-limited JWKS refresh.                                                |
| Profile          | `email`, `user_metadata.full_name`/`name`, `user_metadata.avatar_url`/`picture` are display data only, never used for authorisation. |

Tokens are never logged, never put in URLs, never stored in `localStorage`.

Local and test environments use a mock Supabase Auth server (E2E: `http://127.0.0.1:54329`)
that signs ES256 tokens with a generated key and serves the JWKS. There is no
authentication bypass in any service.

## 2. Database roles (see migration 0002)

| Role               | Used by                   | Connection setting       | Local URL                                                                                |
| ------------------ | ------------------------- | ------------------------ | ---------------------------------------------------------------------------------------- |
| `devasya_app`      | API request handling      | `DATABASE_URL`           | `postgresql+asyncpg://devasya_app:devasya_app_dev_password@localhost:5433/devasya`       |
| `devasya_worker`   | ARQ outbox relay + worker | `WORKER_DATABASE_URL`    | `postgresql+asyncpg://devasya_worker:devasya_worker_dev_password@localhost:5433/devasya` |
| `devasya_collab`   | Hocuspocus                | `COLLAB_DATABASE_URL`    | `postgres://devasya_collab:devasya_collab_dev_password@localhost:5433/devasya`           |
| `devasya_migrator` | Alembic only              | `MIGRATION_DATABASE_URL` | as M1                                                                                    |

RLS context: the M1 helper `devasya_api.db.rls.set_request_context` sets
`app.user_id` (and optionally `app.workspace_id`) with `set_config(..., true)`.
Policies use only `app.user_id`, through `app_security.current_user_id()` and
`app_security.member_role(workspace_id)`.

## 3. Roles and permissions

| Operation                                        | owner | editor | viewer    |
| ------------------------------------------------ | ----- | ------ | --------- |
| Read workspace, page tree, page metadata         | yes   | yes    | yes       |
| Open a document (collab)                         | yes   | yes    | read-only |
| Create / rename / re-icon / move / archive pages | yes   | yes    | no        |
| Edit document content (collab updates)           | yes   | yes    | no        |
| Rename workspace                                 | yes   | no     | no        |
| Change member roles / remove members             | yes   | no     | no        |

Non-members get **404** for every workspace-scoped resource (existence is not revealed).
Members without the required role get **403** `forbidden`.

## 4. HTTP API (`/api/v1`, bearer token required on every route below)

Errors use the M1 envelope `{"error": {"code", "message", "request_id", "details"}}`.
Codes: `unauthorized` / `invalid_token` / `token_expired` (401), `forbidden` (403),
`not_found` (404), `conflict` / `page_hierarchy_cycle` (409), `validation_error` (422).
401 responses carry `WWW-Authenticate: Bearer`.

Timestamps are ISO 8601 with offset. IDs are UUID strings.

```
UserProfile     { id, email|null, display_name|null, avatar_url|null }
WorkspaceSummary{ id, name, slug, is_personal, role: "owner"|"editor"|"viewer", created_at, updated_at }
PageNode        { id, workspace_id, parent_page_id|null, title, icon|null, position, has_children, created_at, updated_at }
PageDetail      PageNode + { created_by, archived_at|null, ancestors: [{id, title, icon|null}] (root first),
                             document_name, can_edit }
Paginated<T>    { items: T[], next_cursor: string|null }
```

| Method & path                                       | Body / query                                                                                               | Response                                                                                 |
| --------------------------------------------------- | ---------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------- |
| `POST /me/bootstrap`                                | none. Idempotent: upserts the user from verified claims, ensures one personal workspace + owner membership | 200 `{ user: UserProfile, workspaces: WorkspaceSummary[], default_workspace_id }`        |
| `GET /me`                                           |                                                                                                            | 200 `{ user, workspaces, default_workspace_id }` (404 `not_found` if never bootstrapped) |
| `GET /workspaces`                                   | `?limit=1..100 (50)&cursor=`                                                                               | 200 `Paginated<WorkspaceSummary>`                                                        |
| `POST /workspaces`                                  | `{ name }`                                                                                                 | 201 `WorkspaceSummary`                                                                   |
| `GET /workspaces/{workspace_id}`                    |                                                                                                            | 200 `WorkspaceSummary`                                                                   |
| `GET /workspaces/{workspace_id}/pages/tree`         | `?parent_id=<uuid>` (omit for root) `&limit=1..200 (100)&cursor=`                                          | 200 `Paginated<PageNode>` (non-archived children, ordered by `position, id`)             |
| `POST /workspaces/{workspace_id}/pages`             | `{ title?: str (≤500, default ""), icon?: str                                                              | null, parent_page_id?: uuid                                                              | null, after_page_id?: uuid  | null }`   | 201 `PageDetail` |
| `GET /workspaces/{workspace_id}/pages/{page_id}`    |                                                                                                            | 200 `PageDetail` (archived pages: 404)                                                   |
| `PATCH /workspaces/{workspace_id}/pages/{page_id}`  | any of `{ title, icon (null clears) }` and/or `{ move: { parent_page_id: uuid                              | null, after_page_id?: uuid                                                               | null, before_page_id?: uuid | null } }` | 200 `PageDetail` |
| `DELETE /workspaces/{workspace_id}/pages/{page_id}` | archives the page and all descendants (no physical delete)                                                 | 204                                                                                      |

Rules: `after_page_id`/`before_page_id` must be a sibling under the target parent; neither
means "append last". A move into the page itself or a descendant is 409
`page_hierarchy_cycle`. Parent pages must be in the same workspace and not archived
(otherwise 404/422). `workspace_id` in a body is never accepted.

Every mutation writes its outbox event in the same transaction:

| Event               | aggregate | payload (identifiers only, no titles or content)            |
| ------------------- | --------- | ----------------------------------------------------------- |
| `workspace.created` | workspace | `{ "workspace_id", "is_personal" }`                         |
| `page.created`      | page      | `{ "page_id", "parent_page_id" }`                           |
| `page.updated`      | page      | `{ "page_id", "fields": ["title" \| "icon"] }`              |
| `page.moved`        | page      | `{ "page_id", "from_parent_page_id", "to_parent_page_id" }` |
| `page.archived`     | page      | `{ "page_id", "archived_page_ids": [uuid, ...] }`           |

Payload schema version: every payload also carries `"v": 1`.

## 5. Collaboration

| Item             | Value                                                                                                                                                                                                                        |
| ---------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| URL              | `NEXT_PUBLIC_COLLAB_URL` (default `ws://localhost:1234`)                                                                                                                                                                     |
| Document name    | `workspace/{workspace_uuid}/page/{page_uuid}`; lowercase canonical UUIDs; regex `^workspace/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/page/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$` |
| Token            | Supabase access token via the HocuspocusProvider `token` option (a function returning the current token)                                                                                                                     |
| Authorisation    | Server loads the page by id, requires `pages.workspace_id` = name's workspace, not archived, and a membership for `sub`. viewer → read-only connection                                                                       |
| Yjs fragment     | BlockNote's `doc.getXmlFragment("document-store")`                                                                                                                                                                           |
| Awareness `user` | `{ id, name, color }`; color derived deterministically from user id                                                                                                                                                          |
| Persistence      | `page_documents.yjs_state` (bytea, `Y.encodeStateAsUpdate`), `version` incremented on every store                                                                                                                            |
| Allowed origins  | `COLLAB_ALLOWED_ORIGINS` (default `http://localhost:3000`)                                                                                                                                                                   |

Close reasons sent to clients are generic (`permission-denied` / `Unauthorized`), never
details about other workspaces.

## 6. Frontend integration points

- Editor component (owned by `src/features/editor/`), client-only:

  ```ts
  export interface PageEditorProps {
    workspaceId: string;
    pageId: string;
    documentName: string; // from PageDetail.document_name
    canEdit: boolean; // from PageDetail.can_edit (server also enforces)
    user: { id: string; name: string; avatarUrl?: string | null };
    collabUrl: string; // env.NEXT_PUBLIC_COLLAB_URL
    getAccessToken: () => Promise<string>; // current Supabase access token
  }
  export function PageEditor(props: PageEditorProps): React.JSX.Element;
  // src/features/editor/index.ts re-exports PageEditor, PageEditorProps and:
  export function clearOfflineDocuments(): Promise<void>; // deletes every devasya IndexedDB doc cache
  ```

- Offline cache: IndexedDB database names `devasya-doc:{userId}:{workspaceId}:{pageId}`.
  The shell calls `clearOfflineDocuments()` on sign-out and when the signed-in user id
  changes.
- TanStack Query keys always start with `["user", userId, ...]`; the cache is cleared on
  sign-out and on user change.

## 7. Local ports

| Service                         | Port  |
| ------------------------------- | ----- |
| web (Next.js)                   | 3000  |
| API (FastAPI)                   | 8000  |
| collab (Hocuspocus)             | 1234  |
| Postgres                        | 5433  |
| Redis                           | 6379  |
| Mock Supabase Auth (tests only) | 54329 |
