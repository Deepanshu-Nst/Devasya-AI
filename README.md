# Devasya

The workspace that keeps itself up to date. **Talk. Ask. Delegate.**

Devasya is an AI-native workspace: capture voice, text, documents and web content; the
AI organises it into pages and databases, answers questions with citations, and carries
out multi-step work. Every AI change is previewed before you approve it and can be
undone. Product spec: [`docs/PRODUCT_SPEC.md`](docs/PRODUCT_SPEC.md).

**Status: Milestone 1 (foundation).** The repository has the service skeletons, the UI
shell, local infrastructure, CI and architecture docs. Product features start in M2.
See [`docs/milestones/M1.md`](docs/milestones/M1.md).

## Layout

| Path          | What                                                              |
| ------------- | ----------------------------------------------------------------- |
| `apps/web`    | Next.js 16 frontend (App Router, Tailwind 4, Radix/shadcn)        |
| `apps/api`    | FastAPI backend, Alembic migrations                               |
| `apps/collab` | Hocuspocus/Yjs collaboration service                              |
| `packages/ui` | Design system                                                     |
| `ml/`         | Training and evaluation pipelines                                 |
| `infra/`      | Docker Compose (Postgres + pgvector, Redis), deployment templates |
| `docs/`       | Architecture, ADRs, milestones                                    |
| `legacy/`     | Frozen pre-M1 prototype (not built or deployed)                   |

## Prerequisites

- Node.js 22.12+ and pnpm 10.20+ (`corepack enable`)
- Python 3.12 and [uv](https://docs.astral.sh/uv/) 0.14+
- Docker with the Compose plugin
- GNU Make

## Local setup

```bash
make setup        # pnpm install + uv sync (api, ml) + copy .env templates
make infra-up     # Postgres 17 + pgvector on localhost:5433, Redis on localhost:6379
make migrate      # Alembic upgrade head as the migration role
```

Run each service in its own terminal:

```bash
make dev-api      # http://localhost:8000  (GET /health/live, /health/ready, /api/v1/health)
make dev-collab   # http://localhost:1234/health  (WebSocket on the same port)
make dev-web      # http://localhost:3000
```

The Postgres host port defaults to 5433 to avoid clashing with a local Postgres. Change
`POSTGRES_PORT` in a copy of `.env.example` if needed and update `apps/api/.env` to match.

## Quality checks

```bash
make check            # secret scan, lint, typecheck, unit tests, builds
make test-integration # API tests against the compose database (needs make infra-up)
make e2e              # Playwright tests for the web app
make help             # all targets
```

CI (`.github/workflows/ci.yml`) runs the same checks and needs no production
credentials.

## Documentation

- [System overview](docs/architecture/system-overview.md)
- [Database strategy](docs/architecture/database-strategy.md)
- [AI architecture](docs/architecture/ai-architecture.md)
- [Security model](docs/architecture/security-model.md)
- [Event pipeline](docs/architecture/event-pipeline.md)
- [ADR 0001: technology stack](docs/decisions/0001-technology-stack.md)
