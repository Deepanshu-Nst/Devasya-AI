# Row level security and tenant isolation (M2)

This describes what migration `0002_workspace_core` and `apps/api` implement. Verified by
`apps/api/tests/integration/test_tenant_isolation.py` against real Postgres.

## Layers

1. **Authentication** (application): `auth/verifier.py` verifies the Supabase JWT. The verified `sub`
   is the only identity the API uses.
2. **Authorisation in the service layer** (application): `services/access.py` looks up the caller's
   role per request and applies the permission matrix (`domain/roles.py`). Non-members get 404,
   members without the permission 403.
3. **Row level security** (database): the same rules, enforced even if a service check is missing or
   a query forgets a `WHERE`. This is the backstop, not the primary check.

| Check                                                   | Application             | RLS / DB                                   |
| ------------------------------------------------------- | ----------------------- | ------------------------------------------ |
| Token validity, role `authenticated`, no anonymous      | yes                     |                                            |
| Workspace membership (404 for non-members)              | yes                     | yes                                        |
| Role needed for page create/rename/move/archive (403)   | yes                     | yes                                        |
| Owner-only workspace rename, membership changes         | yes (planned routes)    | yes                                        |
| `created_by` / `actor_user_id` equals the verified user |                         | yes                                        |
| Page and document stay in one workspace                 |                         | composite FKs, no UPDATE on `workspace_id` |
| No page cycles                                          | yes (pre-checks parent) | trigger `ck_pages_no_cycle`                |
| Owner membership cannot be demoted or removed           |                         | trigger                                    |
| No physical page delete                                 | yes                     | no DELETE privilege                        |

## Roles and grants

| Role               | Login | Purpose                         | Key privileges                                                                      |
| ------------------ | ----- | ------------------------------- | ----------------------------------------------------------------------------------- |
| `devasya_migrator` | yes   | owns schema, runs Alembic       | subject to FORCE RLS and has no policies, so it sees no tenant rows                 |
| `devasya_app`      | yes   | API requests                    | column-level grants (below). Not owner, not superuser, no `BYPASSRLS`               |
| `devasya_authz`    | no    | owns `app_security.member_role` | `SELECT (workspace_id, user_id, role)` on `memberships`, own `USING (true)` policy  |
| `devasya_worker`   | yes   | outbox relay                    | `SELECT` and queue-column `UPDATE` on `outbox_events`; `SELECT, INSERT` on receipts |
| `devasya_collab`   | yes   | Hocuspocus                      | read page and membership ids; read/update `page_documents.yjs_state`, `version`     |

`devasya_app` specifics: `INSERT`/`UPDATE` only on listed columns (no `workspace_id` update, no
`created_at`/`updated_at`), no `DELETE` on `pages`, `users`, `workspaces`, no read of
`page_documents.yjs_state`, and `INSERT` only on `outbox_events` (it cannot read the outbox back,
so the API generates event ids client-side and never uses `RETURNING` there).

All policies name their role (`TO devasya_app`, never `PUBLIC`), so a policy for one role never applies to another.
Every table has `ENABLE` and `FORCE ROW LEVEL SECURITY` (checked by a meta test).

## Transaction-local context

`db/rls.py::set_request_context(session, user_id, workspace_id=None)` runs
`set_config('app.user_id', :uid, true)`. The third argument `true` makes it transaction-local, so a
pooled connection cannot carry a user into the next transaction (test 15 uses `pool_size=1`, A then B
then no context, including after a rolled-back transaction). `app.workspace_id` is optional, is
never read by a policy, and is not trusted.

`app_security.current_user_id()` returns `NULL` with no context (matches no row) and raises on a
malformed value (fail closed). `db/tenant.py::get_tenant_session` opens `session.begin()`, sets the
context from the principal, yields the session, commits on success and rolls back on error. It is
declared with `scope="function"` so the commit happens before the response is sent.

## Helper functions (schema `app_security`, no PUBLIC access)

- `current_user_id()`: described above.
- `member_role(workspace_id)`: `SECURITY DEFINER`, owned by `devasya_authz`, `search_path = ''`.
  Returns the caller's role. It reads `memberships` through the authz role's own policy, so the
  `memberships` policies can call it without recursive policy evaluation and nobody needs `BYPASSRLS`.
- `set_updated_at()`, `pages_guard_hierarchy()`, `memberships_protect_owner()`: triggers.

## Policies (devasya_app unless noted)

| Table                   | SELECT                  | INSERT (WITH CHECK)                                                      | UPDATE                              | DELETE                                      |
| ----------------------- | ----------------------- | ------------------------------------------------------------------------ | ----------------------------------- | ------------------------------------------- |
| `users`                 | own row                 | own row                                                                  | own row                             | none                                        |
| `workspaces`            | owner or member         | `owner_user_id` = caller                                                 | owner role                          | none                                        |
| `memberships`           | own rows and co-members | owner role, or caller adds themselves as `owner` of a workspace they own | owner role                          | owner role (owner row protected by trigger) |
| `pages`                 | member                  | owner/editor and `created_by` = caller                                   | owner/editor (both USING and CHECK) | no privilege                                |
| `page_documents`        | member (no `yjs_state`) | owner/editor                                                             | none (collab only)                  | none                                        |
| `blocks`                | member                  | owner/editor                                                             | owner/editor                        | owner/editor                                |
| `outbox_events`         | none (worker only)      | owner/editor, `actor_user_id` = caller                                   | none (worker only)                  | none                                        |
| `outbox_event_receipts` | worker only             | worker only                                                              | none                                | none                                        |

## Isolation matrix and tests

Each row is an explicit test in `tests/integration/test_tenant_isolation.py` (SQL as `devasya_app`
and HTTP with signed test JWTs where both apply).

| #       | Property                                                                                                                                                                                      |
| ------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 1-2     | A reads workspace A and A's pages                                                                                                                                                             |
| 3, 4, 7 | B cannot read A's workspace, `page_documents`, `blocks`                                                                                                                                       |
| 5, 6    | B cannot modify or archive A's pages, cannot insert blocks into A                                                                                                                             |
| 8       | no user context: zero rows on every table (outbox: no privilege), no writes, malformed context errors                                                                                         |
| 9       | B using A's workspace id: HTTP 404, body `workspace_id` rejected (422), SQL insert fails `WITH CHECK`                                                                                         |
| 10      | editor cannot make themselves owner, rename the workspace, or change its owner                                                                                                                |
| 11      | viewer: HTTP 403 on create, rename, move, archive; SQL insert fails, update affects 0 rows                                                                                                    |
| 12      | page cannot change workspace (no column privilege), parent and document must share the workspace (FK)                                                                                         |
| 13      | page cannot become its own ancestor (itself, child, descendant): HTTP 409 and DB trigger                                                                                                      |
| 14      | direct page UUID by a non-member: 404 (same body as an unknown id), 0 rows                                                                                                                    |
| 15      | connection pool reuse cannot leak context                                                                                                                                                     |
| meta    | all `public` tables have RLS enabled and forced (`alembic_version` excluded: bookkeeping); `devasya_app` owns nothing, no superuser/`BYPASSRLS`/`DELETE` on pages; no policy targets `PUBLIC` |

## Error mapping

`db/errors.py` maps `check_violation` on `ck_pages_no_cycle`/`ck_pages_not_own_parent` to 409
`page_hierarchy_cycle`, unique/FK violations to 409 `conflict`, `insufficient_privilege` (includes
RLS violations) to 403 `forbidden`, other check/format errors to 422. Unknown database errors are
not mapped and become the generic 500 envelope. SQL text and constraint names are never returned.

## Operational notes

- A JWKS outage returns 503 `auth_unavailable` (no token is accepted without a verified signature).
- Tokens and claims are never logged; only the user id appears in tenant context.
- Seeding in tests goes through the API or `devasya_app` with `app.user_id`; the owner role cannot
  see tenant rows.

## Membership management and invitations (M2.1)

Policies and grants added by migration `0003` that the members/invitations API relies on:

- `memberships`: owners may UPDATE only to `editor`/`viewer` (`WITH CHECK`), so owner promotion
  is impossible for `devasya_app`; a viewer's own-row UPDATE matches no row (USING requires
  owner). DELETE is owner-only. `devasya_invites` may INSERT only the caller's own membership
  with a non-owner role. Triggers raise `ck_memberships_owner_protected` and
  `ck_memberships_last_owner` (409 `owner_protected` / `last_owner`).
- `users`: `users_comember_select` (via `app_security.shares_workspace`, owned by
  `devasya_authz`) lets co-members read profile rows. The service returns `email` to owners only.
- `workspace_invitations`: owner-only SELECT/INSERT/UPDATE. `devasya_app` has column-level
  SELECT without `token_hash`, INSERT of `token_hash`, and UPDATE of `revoked_at` only. The
  INSERT policy requires `invited_by = current user`, role editor/viewer and an expiry between
  now and 30 days. Invitees are not members, so preview and accept run through the SECURITY
  DEFINER functions owned by the NOLOGIN role `devasya_invites` (empty `search_path`, no PUBLIC
  execute, user context required).
- Tests (`tests/integration/test_members_api.py`, `test_invitations_api.py`) run against real
  PostgreSQL as `devasya_app` and cover: viewer/editor 403, non-member and cross-workspace 404,
  self-promotion via API and direct SQL, last owner, `token_hash` 42501, concurrent double
  accept, expiry, and `devasya_access` notifications (LISTEN as `devasya_collab`).
