# Deployment topology

Status: templates for planning. Nothing is deployed in M1. Replace app names and regions before use.

| Component                          | Host                        | Notes                                                                                      |
| ---------------------------------- | --------------------------- | ------------------------------------------------------------------------------------------ |
| Web (`apps/web`, Next.js)          | Vercel                      | Env vars in Vercel project settings                                                        |
| API (`apps/api`, FastAPI)          | Fly.io app `devasya-api`    | internal port 8000, health `GET /health/ready`                                             |
| Collab (`apps/collab`, Hocuspocus) | Fly.io app `devasya-collab` | internal port 1234, health `GET /health`, WebSocket                                        |
| Worker (ARQ)                       | Fly.io app `devasya-worker` | **Planned.** Entrypoint arrives in M2; `fly.worker.toml` is a placeholder                  |
| Postgres + pgvector                | Neon                        | Two roles: `devasya_app` (runtime, no DDL, no RLS bypass) and `devasya_migrator` (Alembic) |
| Auth + private file storage        | Supabase                    | JWT verification in API and collab arrives in M2                                           |
| Redis                              | Upstash or Fly-hosted Redis | Queue and cache for ARQ                                                                    |
| LLM observability                  | Langfuse                    | Planned                                                                                    |
| Errors and tracing                 | Sentry, OpenTelemetry       | Planned for M2                                                                             |

## Roles

The local compose stack mirrors the production role split. The API connects as `devasya_app`.
Migrations run as `devasya_migrator`, which owns the schema. Create both roles in Neon and grant
privileges the same way as `infra/docker/postgres/init/01-init-devasya.sh`.

## Secrets

Templates contain no secrets. Set them per app:

```sh
fly secrets set -a devasya-api \
  DATABASE_URL='postgresql+asyncpg://devasya_app:...@<neon-host>/devasya' \
  MIGRATION_DATABASE_URL='postgresql+asyncpg://devasya_migrator:...@<neon-host>/devasya'
fly secrets set -a devasya-collab   # M2: Supabase JWT settings, database URL
```

Run the migration URL only from the release step or CI, not as a runtime secret of long-lived machines
where avoidable.

## Deploy

```sh
fly deploy -c infra/deployment/fly.api.toml
fly deploy -c infra/deployment/fly.collab.toml
```

Build context is the repository root for collab and, since M3, for the API/worker image
(`apps/api/Dockerfile` copies `ml/` because the API depends on the local `devasya-ml` package; the
worker image adds `--build-arg UV_EXTRAS="--extra inference"`). Pass
`--dockerfile`/context flags as needed. The API Dockerfile path is owned by `apps/api`.
