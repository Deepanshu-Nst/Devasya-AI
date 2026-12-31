# Deployment and operations

Status: **templates, never deployed.** Nothing in this repository has been deployed to staging or
production. Replace app names and regions before use. Deploying is a separate, explicit decision.

> **Security gate before any deploy.** Credentials were exposed in an earlier remote history.
> Treat every credential that ever lived in that history (database passwords, Supabase keys, LLM
> keys, secrets in `apps/api/.env`) as compromised until it has been rotated and the rotation is
> recorded. Do not assume rotation has happened.

## Topology

| Component                    | Host (planned)              | Process / entrypoint                                                 | Health                               |
| ---------------------------- | --------------------------- | -------------------------------------------------------------------- | ------------------------------------ |
| Web (`apps/web`, Next.js 16) | Vercel                      | `next build` / `next start`                                          | `GET /`                              |
| API (`apps/api`, FastAPI)    | Fly.io `devasya-api`        | `uvicorn devasya_api.main:app` (`fly.api.toml`)                      | `GET /health/live`, `/health/ready`  |
| Indexing worker (ARQ)        | Fly.io `devasya-worker`     | process `worker`: `arq devasya_api.workers.settings.WorkerSettings`  | process supervision                  |
| Agent worker (ARQ)           | Fly.io `devasya-worker`     | process `agent`: `arq …workers.agent_settings.AgentWorkerSettings`   | process supervision                  |
| Collab (Hocuspocus)          | Fly.io `devasya-collab`     | `apps/collab` (`fly.collab.toml`)                                    | `GET /health`                        |
| Postgres 16 + pgvector       | Neon                        | roles below                                                          | —                                    |
| Auth                         | Supabase (Google sign-in)   | —                                                                    | —                                    |
| Redis                        | Upstash or Fly Redis        | ARQ queues, rate limits, voice tickets and session slots             | —                                    |
| Errors and traces            | Sentry, OpenTelemetry OTLP  | `SENTRY_DSN`, `OTEL_EXPORTER_OTLP_ENDPOINT`                          | —                                    |

## Database roles

Same split as `infra/docker/postgres/init/01-init-devasya.sh`; create them in Neon the same way.

| Role               | Used by                         | Notes                                                    |
| ------------------ | ------------------------------- | -------------------------------------------------------- |
| `devasya_migrator` | release step only (Alembic)     | owns the schema; never a runtime secret of long-lived VMs |
| `devasya_app`      | API (`DATABASE_URL`)            | no DDL, RLS enforced, no bypass                          |
| `devasya_worker`   | workers (`WORKER_DATABASE_URL`) | lifecycle columns only                                   |
| `devasya_collab`   | collab (`COLLAB_DATABASE_URL`)  | document snapshots and the block projection              |

## Configuration

Startup validation refuses unsafe production settings, so a misconfigured process fails fast
instead of running open:

- API (`apps/api/src/devasya_api/core/config.py`, `APP_ENV=staging|production`): explicit
  `DATABASE_URL`, `REDIS_URL` and `WORKER_DATABASE_URL`; `DATABASE_URL` differs from
  `MIGRATION_DATABASE_URL`; https `SUPABASE_URL`; https `CORS_ALLOWED_ORIGINS` without `*`;
  evaluation dashboard off.
- Collab (`apps/collab/src/config.ts`, `COLLAB_ENV=production`): `COLLAB_AUTH_MODE=supabase`,
  access listener on, https `SUPABASE_URL` and origins, `COLLAB_DATABASE_URL` set.
- Web (`apps/web/src/lib/env.ts`): `NEXT_PUBLIC_SUPABASE_URL`,
  `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY`, `NEXT_PUBLIC_SITE_URL`, `NEXT_PUBLIC_API_BASE_URL`,
  `NEXT_PUBLIC_COLLAB_URL`. These are inlined at build time: rebuild after changing them.

Secrets, per app (values never in templates, logs or the repository):

```sh
fly secrets set -a devasya-api \
  DATABASE_URL=… REDIS_URL=… WORKER_DATABASE_URL=… \
  SUPABASE_URL=https://<project>.supabase.co SUPABASE_PUBLISHABLE_KEY=… \
  CORS_ALLOWED_ORIGINS=https://<web-host> WEB_APP_URL=https://<web-host> \
  COLLAB_INTERNAL_URL=http://devasya-collab.internal:1234 COLLAB_INTERNAL_SECRET=… \
  LLM_PROVIDER=groq LLM_MODEL=… LLM_API_KEY=… SENTRY_DSN=…
fly secrets set -a devasya-worker DATABASE_URL=… WORKER_DATABASE_URL=… REDIS_URL=… \
  LLM_PROVIDER=… LLM_MODEL=… LLM_API_KEY=… SENTRY_DSN=…
fly secrets set -a devasya-collab SUPABASE_URL=… COLLAB_DATABASE_URL=… \
  COLLAB_ALLOWED_ORIGINS=https://<web-host> COLLAB_INTERNAL_SECRET=… COLLAB_SENTRY_DSN=…
```

`COLLAB_INTERNAL_SECRET` must be the same value (at least 32 characters) on the API and collab.

Provider limits that matter in production (defaults in `config.py`): `LLM_TIMEOUT_SECONDS=60`,
`LLM_MAX_RETRIES=2`, `RETRIEVAL_TIMEOUT_SECONDS=15`, `AGENT_TIMEOUT_SECONDS=300`,
`ASK_RATE_LIMIT_PER_MINUTE`, `AGENT_RATE_LIMIT_PER_MINUTE`, `VOICE_MAX_SESSIONS(_PER_USER)`,
`VOICE_SESSION_TIMEOUT_SECONDS=900`, `VOICE_IDLE_TIMEOUT_SECONDS=120`. A provider rate limit or
timeout surfaces to users as a plain retryable message; nothing is retried without bound.

## Release procedure

1. Back up (below) and confirm the restore point exists.
2. Migrate from CI or a one-off machine with the migrator role:
   `MIGRATION_DATABASE_URL=… uv run alembic upgrade head` (in `apps/api`). Migrations are
   forward-only; read each new revision before applying it to production data.
3. Deploy the API, then the workers, then collab, then the web build:
   `fly deploy -c infra/deployment/fly.api.toml` (and `fly.worker.toml`, `fly.collab.toml`).
   Build context is the repository root; the API image copies `ml/`, and the worker image builds
   with `UV_EXTRAS="--extra inference"`.
4. Check `GET /health/ready` (PostgreSQL, pgvector and Redis; 503 if any fails) and collab
   `GET /health`, then sign in with a staging account and run the journeys in
   `docs/milestones/V0_V1_FINAL_REPORT.md`.

Rollback: redeploy the previous image. Because migrations are forward-only, a rollback that
crosses a migration needs a database restore; prefer a forward fix.

## Backups and restore

- **Postgres (Neon):** enable point-in-time restore on the production branch and keep at least 7
  days. Before every migration create a named branch (`neon branches create --name pre-<rev>`).
  Restore = create a branch at the chosen timestamp, verify it, then point `DATABASE_URL`,
  `WORKER_DATABASE_URL` and `COLLAB_DATABASE_URL` at it.
- **Logical dump (portable copy, weekly and before major releases):**
  `pg_dump --format=custom --no-owner --role=devasya_migrator "$MIGRATION_URL" > devasya.dump`.
  Restore into an empty database that already has the four roles:
  `pg_restore --no-owner --role=devasya_migrator -d "$TARGET_URL" devasya.dump`, then run
  `alembic current` to confirm the revision. Store dumps encrypted; they contain user content.
- **Redis** holds no source of truth (queues, rate limits, voice tickets). Losing it delays queued
  runs; the worker sweeper re-enqueues `queued` runs and the outbox relay resumes.
- **Restore drill:** restore the latest dump into a scratch database, migrate to head and run the
  integration suite against it. Not yet performed.

## Observability

- JSON logs (`LOG_FORMAT=json`) with request ids; statement parameters, transcripts, audio and
  tokens are never logged.
- Sentry for API, workers, collab and web; OpenTelemetry traces with `OTEL_EXPORTER_OTLP_ENDPOINT`.
- Voice sessions record latency metrics only (`voice_sessions.metrics`), never audio or text.

## Operational notes

- **Access revocation.** Removing a member or changing a role raises `pg_notify('devasya_access')`.
  Collab closes that user's document connections, and every API process ends that user's live
  voice sessions in that workspace (`apps/api/src/devasya_api/voice/access.py`). Each API process
  holds one extra Postgres connection for this LISTEN once voice has been used, and re-checks live
  sessions after reconnecting and every 60 seconds.
- **Workers** are safe to restart: runs hold leases and resume from LangGraph checkpoints; the
  outbox is at-least-once and idempotent per event.
