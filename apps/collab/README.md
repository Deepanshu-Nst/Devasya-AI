# @devasya/collab

Real-time collaboration service (Hocuspocus 4.11 + Yjs). M2: Supabase JWT authentication,
Postgres authorisation, and binary Yjs persistence. Design: `docs/architecture/collaboration.md`.

## Endpoints

| Endpoint                                                                    | Behaviour                                                                                                                                                                |
| --------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `GET /health`                                                               | `200 {"status":"ok","service":"devasya-collab","version":"<semver>"}`                                                                                                    |
| `GET /ready`                                                                | `200 {"status":"ready","access":{...}}` if the database answers (access = listener state, session count, close counts; no secrets), else `503`; `404` without a database |
| `POST /internal/v1/documents/snapshot`, `POST /internal/v1/documents/apply` | Internal document service for the API (signed requests, see below). `404` unless `COLLAB_INTERNAL_SECRET` is set                                                         |
| any other HTTP path                                                         | `404 {"error":"not_found"}`                                                                                                                                              |
| WebSocket (Hocuspocus protocol)                                             | Origin must be allow-listed; `onAuthenticate` verifies the JWT and page access                                                                                           |

Default bind: `127.0.0.1:1234`.

## Configuration (environment)

| Variable                        | Default                                         | Notes                                                                                                                           |
| ------------------------------- | ----------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------- |
| `COLLAB_HOST` / `COLLAB_PORT`   | `127.0.0.1` / `1234`                            | bind address, 0-65535                                                                                                           |
| `COLLAB_ENV`                    | `development`                                   | `development`, `test`, `staging`, `production`                                                                                  |
| `LOG_LEVEL`                     | `info`                                          | `debug`, `info`, `warn`, `error`                                                                                                |
| `COLLAB_AUTH_MODE`              | see note                                        | `supabase` or `disabled` (rejects every connection)                                                                             |
| `SUPABASE_URL`                  | unset                                           | if set and auth mode is unset, mode becomes `supabase`                                                                          |
| `SUPABASE_JWT_ISSUER`           | `${SUPABASE_URL}/auth/v1`                       |                                                                                                                                 |
| `SUPABASE_JWKS_URL`             | `${SUPABASE_URL}/auth/v1/.well-known/jwks.json` |                                                                                                                                 |
| `SUPABASE_JWT_AUDIENCE`         | `authenticated`                                 |                                                                                                                                 |
| `SUPABASE_JWT_ALGORITHMS`       | `ES256,RS256`                                   | `HS256` only together with the legacy secret                                                                                    |
| `SUPABASE_JWT_LEGACY_SECRET`    | unset                                           | server-only HS256 opt-in                                                                                                        |
| `COLLAB_DATABASE_URL`           | unset                                           | Postgres URL for role `devasya_collab`; required in supabase mode                                                               |
| `COLLAB_ALLOWED_ORIGINS`        | `http://localhost:3000`                         | comma-separated, no trailing slash                                                                                              |
| `COLLAB_SENTRY_DSN`             | unset                                           | Sentry is enabled only when set                                                                                                 |
| `COLLAB_STORE_DEBOUNCE_MS`      | `2000`                                          | Hocuspocus store debounce                                                                                                       |
| `COLLAB_STORE_MAX_DEBOUNCE_MS`  | `10000`                                         | maximum delay before a store; must be >= debounce                                                                               |
| `COLLAB_DB_POOL_MAX`            | `10`                                            | pool size                                                                                                                       |
| `COLLAB_AUTHZ_RECHECK_MS`       | `30000`                                         | re-authorisation sweep over all live connections                                                                                |
| `COLLAB_AUTHZ_MAX_STALENESS_MS` | `60000`                                         | close connections not re-verified within this window; >= recheck                                                                |
| `COLLAB_LISTENER_ENABLED`       | `true` in supabase mode                         | `LISTEN devasya_access`; required in production                                                                                 |
| `COLLAB_INTERNAL_SECRET`        | unset                                           | HS256 secret shared with the API, >= 32 chars, never logged; unset disables `/internal/v1/*` (404); needs `COLLAB_DATABASE_URL` |

Auth mode default: `supabase` when `SUPABASE_URL` is set, otherwise `disabled`. Production requires
mode `supabase`, an `https` `SUPABASE_URL`, `https` origins and a database URL. Invalid values stop
the process at startup. Copy `.env.example` for local values (placeholders only).

## Document names

`workspace/{workspace_uuid}/page/{page_uuid}` with lowercase canonical UUIDs. Anything else is
rejected before any database access.

## Module layout

- `src/config.ts` zod-validated env
- `src/document-name.ts` name parsing
- `src/jwt.ts` Supabase JWT verification (jose); `src/auth.ts` the fail-closed connection flow
- `src/authorization.ts` page + membership query, roles
- `src/persistence.ts` `DocumentStore`, Postgres store (binary `yjs_state`)
- `src/db.ts` pg pool; `src/origin.ts` Origin allow-list; `src/observability.ts` Sentry reporter
- `src/server.ts` `createCollabServer(config, deps)`; `src/runtime.ts` production wiring;
  `src/index.ts` entry with SIGTERM/SIGINT graceful shutdown (flushes pending stores)
- `src/access/` live authorisation: `registry.ts` (sessions, leases, idempotent close),
  `listener.ts` (`LISTEN devasya_access`, backoff), `recheck.ts` (batched sweep, staleness),
  `index.ts` (`AccessControl` facade used by `server.ts`). See "Live authorization (M2.1)" in
  `docs/architecture/collaboration.md`.
- `src/internal/` document mutation service for agent changesets (M4): `http.ts` (routes, body
  limit, error mapping), `auth.ts` (HS256 JWT, body hash, jti replay cache, membership query),
  `schema.ts` (zod, operation vocabulary), `blocks.ts` (BlockNote XML reader, snapshot,
  fingerprints), `mutate.ts` (dry run + apply + inverse operations), `service.ts` (direct
  connection, per-document lock, store verification). See "Document service" in
  `docs/architecture/agent-changesets.md`.
- `src/health.ts` HTTP handler; `src/logger.ts` JSON-lines logger

## Hocuspocus v4 notes

- `onRequest`: write the response, then reject with a falsy value to skip Hocuspocus's own `200 Welcome`.
- `onUpgrade`: write `403`, destroy the socket and reject with a falsy value to refuse an upgrade.
- `onAuthenticate`: set `connectionConfig.readOnly = true` for read-only connections; the returned
  object becomes the connection context. Throwing sends `permission-denied`.
- `onStoreDocument` can run without any connection (after the last client left), so it must not
  depend on the context. `destroy()` flushes pending debounced stores.

## Tests

`pnpm test` needs local Postgres on `localhost:5433` (migration 0002 applied). Data is seeded
through `devasya_app` with `set_config('app.user_id', ...)`; tests use fresh random UUIDs and
locally generated ES256 keys. Override with `COLLAB_TEST_APP_DATABASE_URL` and `COLLAB_TEST_DATABASE_URL`.

## Scripts

`pnpm dev`, `pnpm build`, `pnpm start`, `pnpm lint`, `pnpm typecheck`, `pnpm test`.

## Docker

Build from the repo root: `docker build -f apps/collab/Dockerfile -t devasya-collab .`
The image runs as the non-root `node` user and exposes 1234.
