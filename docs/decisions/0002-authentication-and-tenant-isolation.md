# ADR 0002: Authentication and tenant isolation

Status: accepted (M2, 2026-12-18)

## Context

M2 introduces the first tenant data: users, workspaces, memberships, pages, page
documents, blocks and outbox events. Identity comes from Supabase Auth; data lives in a
separate Neon PostgreSQL database, so Postgres cannot read `auth.users` and cannot rely on
Supabase's `auth.uid()`. M1 already created a restricted runtime role (`devasya_app`), a
migration role (`devasya_migrator`) and a transaction-scoped context helper
(`set_request_context`, setting `app.user_id`).

## Decision

1. **Every service verifies the Supabase access token itself.** The API (PyJWT) and the
   collaboration server (jose) verify the signature against the project JWKS with an
   explicit asymmetric algorithm allow-list, then check `iss`, `aud`, `exp`, `nbf`, `iat`,
   `sub` (UUID), `role = authenticated` and `is_anonymous != true`. HS256 is accepted only
   when a legacy secret is configured server-side. Unknown `kid` causes one rate-limited
   JWKS refresh (key rotation). No service calls Supabase's user endpoint per request.
2. **The verified `sub` is the database identity.** `users.id = sub`. It reaches Postgres
   only through `set_config('app.user_id', sub, true)` at the start of each transaction.
3. **RLS is forced on every table and every policy names its role.** Policies never apply
   to `PUBLIC`, so a policy written for the collab or worker role can never widen access
   for `devasya_app`.
4. **Membership checks use one SECURITY DEFINER function owned by a NOLOGIN role.**
   `app_security.member_role(workspace_id)` runs as `devasya_authz`, which may only read
   three columns of `memberships` under its own `USING (true)` policy. This avoids
   recursive policy evaluation on `memberships` without granting `BYPASSRLS` to anyone.
5. **Privileges are explicit and column-scoped.** `devasya_app` cannot delete pages
   (archive only), cannot update any `workspace_id`, `created_by` or `owner_user_id`
   column, cannot read Yjs state, and can only append to the outbox.
6. **Separate least-privilege roles for the other runtimes.** `devasya_worker` reads and
   updates outbox queue metadata only. `devasya_collab` reads page and membership
   identifiers and reads/updates `page_documents` state only.
7. **Defence in depth.** The API checks membership and role in its service layer (404 for
   non-members, 403 for insufficient role) and RLS enforces the same rules underneath.

## Alternatives considered

- **Call Supabase `/auth/v1/user` on each request.** Adds latency and a hard runtime
  dependency; JWKS verification gives the same guarantee for asymmetric keys.
- **A BYPASSRLS helper role, or not forcing RLS on `memberships`.** Either removes the
  database as a second line of defence for the most sensitive table.
- **Policies that query `memberships` directly.** Causes infinite-recursion errors for
  policies on `memberships` itself and for cross-table chains.
- **Worker and collab using `devasya_app` with a user context.** The worker processes
  events across workspaces and the collab store can run after the last user disconnects,
  so neither has a natural user context. Dedicated roles with narrow grants are explicit
  and auditable.

## Consequences

- Roles `devasya_authz`, `devasya_worker` and `devasya_collab` must be provisioned by the
  platform owner before `alembic upgrade` (the migrator has `NOCREATEROLE`). Locally this
  is `infra/docker/postgres/init/02-devasya-m2-roles.sh` / `make db-provision`. Revision
  0002 fails with a clear message if they are missing.
- The migration role sees no tenant rows (forced RLS, no policies). Future data migrations
  that must touch tenant rows need an explicit, reviewed policy or a dedicated function.
- Supabase session cookies set by `@supabase/ssr` are readable by JavaScript, because the
  browser client refreshes tokens. Mitigations: strict CSP with nonces, `SameSite=Lax`,
  `Secure` in production, short token lifetime, no tokens in `localStorage` or HTML.
