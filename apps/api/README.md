# Devasya API

FastAPI service (Python 3.12, uv). Milestone 1 contains the foundation only: configuration,
logging, request ids, error envelope, health endpoints, database plumbing, Alembic, and typed
boundaries for later milestones. No product features yet.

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
