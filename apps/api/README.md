# Devasya API

FastAPI service (Python 3.12, uv). M1 laid the foundation (configuration, logging, request ids,
error envelope, health, Alembic). M2 adds Supabase JWT verification, the workspace/page schema
with forced row level security, and the `/api/v1` workspace and page API.

## Layout

```
src/devasya_api/
  main.py            create_app() factory and `app`
  core/              config, logging, request context, errors
  middleware/        request id + access log (pure ASGI)
  api/               routes (health) and api/v1 router
  services/          health service and concrete checks
  db/                engine, session, declarative base (no tables), RLS helper
  domain/ agents/ retrieval/ llm/ mcp/ auth/ workers/   M1 boundaries (protocols only)
migrations/          Alembic (async). 0001_extensions: vector, pg_trgm, citext
tests/unit           no network
tests/integration    real PostgreSQL + Redis (marker `integration`)
```

## Endpoints

| Method | Path            | Purpose                                                     |
| ------ | --------------- | ----------------------------------------------------------- |
| GET    | /health/live    | Liveness, no dependency checks                              |
| GET    | /health/ready   | Postgres, pgvector extension, Redis; 503 if any fails       |
| GET    | /api/v1/health  | `{status, service, version, environment}` consumed by web   |
| POST   | /api/v1/me/bootstrap, GET /api/v1/me | user upsert + personal workspace, profile |
| *      | /api/v1/workspaces[/{id}] | list (paginated), create, get                     |
| *      | /api/v1/workspaces/{id}/pages[/tree, /{page_id}] | tree, create, get, patch (rename/icon/move), archive |

All `/api/v1` routes except `health` require `Authorization: Bearer <Supabase access token>`.
The exact request and response shapes are in `docs/architecture/m2-integration-contract.md`.

Errors use `{"error": {"code", "message", "request_id", "details"}}`. Every response carries
`X-Request-ID`.

## Commands (run from apps/api)

```
cp .env.example .env                          # local-dev placeholder credentials
uv sync
uv run uvicorn devasya_api.main:app --reload --port 8000
uv run alembic upgrade head                   # uses MIGRATION_DATABASE_URL (owner role)
uv run alembic downgrade base
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run pytest                                 # unit tests only
uv run pytest -m integration                  # needs docker compose (Postgres :5433, Redis :6379)
```

Schema is changed only through Alembic; `metadata.create_all` is never used. The app connects as
the restricted `devasya_app` role; only Alembic uses `devasya_migrator`.

## Configuration

See `.env.example`. In staging/production, wildcard or non-https CORS origins are rejected,
`DATABASE_URL` and `REDIS_URL` must be set explicitly, and in production `DATABASE_URL` must
differ from `MIGRATION_DATABASE_URL`.

## Auth, tenancy and data model (M2)

* `auth/`: `SupabaseJwtVerifier` checks signature (ES256/RS256 from the project JWKS, cached with a
  TTL and one rate-limited refresh per 30 s on unknown `kid`), `iss`, `aud`, `exp`, `nbf`, `iat`,
  `sub` (canonical UUID), `role == authenticated`, and rejects `is_anonymous`, `anon`,
  `service_role`, `none` and HS* (HS256 only with `SUPABASE_JWT_LEGACY_SECRET`). When the JWKS
  cannot be fetched the request fails closed with 503 `auth_unavailable`. Tokens are never logged.
* `db/tenant.py`: every route gets one transaction with `app.user_id` set from the verified
  principal (`set_config(..., true)`), committed before the response is sent, rolled back on error.
* `services/`: role checks (matrix in the contract), page tree/positions, outbox writer
  `services.events.record_event(session, ...)`.
* Tests: `uv run pytest` (unit, includes runtime-generated ES256 keys, no network) and
  `uv run pytest -m integration` (real Postgres as `devasya_app`; tenant isolation suite in
  `tests/integration/test_tenant_isolation.py`).

See `docs/architecture/rls-and-tenant-isolation.md` and `docs/architecture/workspace-data-model.md`.
