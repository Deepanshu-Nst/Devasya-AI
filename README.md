# Devasya

The workspace that keeps itself up to date. **Talk. Ask. Delegate.**

Devasya is an AI-native workspace: capture voice, text, documents and web content; the
AI organises it into pages and databases, answers questions with citations, and carries
out multi-step work. Every AI change is previewed before you approve it and can be
undone. Product spec: [`docs/PRODUCT_SPEC.md`](docs/PRODUCT_SPEC.md).

**Status: M3 (knowledge engine and Ask), verified locally, not deployed.** Workspaces,
pages and real-time collaborative editing (M2), workspace sharing with live access
revocation (M2.1), and block projection, hybrid search, Cross-Encoder reranking and
grounded, cited answers (M3). See [`docs/milestones/`](docs/milestones/)
([M1](docs/milestones/M1.md), [M2](docs/milestones/M2.md), [M2.1](docs/milestones/M2.1.md),
[M3](docs/milestones/M3.md)).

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
(cd apps/api && uv sync --extra inference)  # local embedding + reranker models (torch, ~1 GB)
make infra-up     # Postgres 17 + pgvector on localhost:5433, Redis on localhost:6379
make db-provision # roles on a volume created before M2/M2.1 (idempotent; fresh volumes get them automatically)
make migrate      # Alembic upgrade head as the migration role
```

Run each service in its own terminal:

```bash
make dev-api      # http://localhost:8000  (GET /health/live, /health/ready, /api/v1/health)
make dev-collab   # http://localhost:1234/health  (WebSocket on the same port)
make dev-web      # http://localhost:3000
make dev-worker   # ARQ outbox relay + worker (indexing: needs EMBEDDING_PROVIDER=local)
```

Knowledge engine and Ask (set in `apps/api/.env`; see `apps/api/.env.example`):

```bash
EMBEDDING_PROVIDER=local          # BAAI/bge-small-en-v1.5 (pinned), runs locally
RERANKER_PROVIDER=local           # cross-encoder/ms-marco-MiniLM-L-6-v2 (pinned)
WORKER_DATABASE_URL=...           # devasya_worker (see .env.example)
LLM_PROVIDER=openai|groq|gemini|openai_compatible   # unset/disabled: Ask returns 503
LLM_MODEL=...  LLM_API_KEY=...    # LLM_BASE_URL for openai_compatible
SUPABASE_PUBLISHABLE_KEY=...      # invitation e-mail verification (public key)
WEB_APP_URL=http://localhost:3000 # invitation links
```

Operations and evaluation:

```bash
make index-health                         # indexing status, oldest pending, dead letters
make projection-rebuild WORKSPACE=<uuid>  # re-project blocks from canonical Yjs
make index-rebuild WORKSPACE=<uuid>       # re-embed a workspace (worker must run)
make dead-letters                         # failed outbox events (ids and error classes)
make ai-evaluation                        # embedding/retrieval/reranker ablations (synthetic set)
make benchmark                            # 100 / 1,000 / 10,000 block benchmark
make rag-evaluate                         # answer metrics with the configured LLM (MOCK=1: mock)
make reranker-train                       # fine-tune the Cross-Encoder on the train split
```

Signing in needs a Supabase project with Google enabled: set `SUPABASE_URL` in
`apps/api/.env`, `COLLAB_AUTH_MODE=supabase`, `SUPABASE_URL` and `COLLAB_DATABASE_URL` in
`apps/collab/.env`, and `NEXT_PUBLIC_SUPABASE_URL` / `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY`
in `apps/web/.env.local` (steps in `docs/architecture/authentication.md`). Without them the
API and collab server reject every request (fail closed). `make e2e` needs none of this: it
runs against a local mock Supabase Auth server (simulated OAuth).

The Postgres host port defaults to 5433 to avoid clashing with a local Postgres. Change
`POSTGRES_PORT` in a copy of `.env.example` if needed and update `apps/api/.env` to match.

## Quality checks

```bash
make check            # secret scan, lint, typecheck, unit tests, builds
make test-integration # API integration + tenant isolation tests (needs make infra-up, make migrate)
make e2e              # Playwright: auth, pages, editor sync, sharing, search, Ask (needs infra + migrate)
make db-audit         # role and privilege audit against the local database
make db-fresh-check   # fresh install on a throw-away Postgres (tmpfs, :5434)
make migrate-roundtrip # upgrade/downgrade/upgrade on a scratch database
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
- [Knowledge engine](docs/architecture/knowledge-engine.md) (projection, indexing, retrieval, Ask)
- [Integration contract M2.1 + M3](docs/architecture/m3-integration-contract.md)
- [ML evaluation](docs/architecture/ml-evaluation.md)
- ADRs: [0001 stack](docs/decisions/0001-technology-stack.md),
  [0002 auth and isolation](docs/decisions/0002-authentication-and-tenant-isolation.md),
  [0003 collaboration](docs/decisions/0003-collaboration-and-document-persistence.md),
  [0004 sharing and revocation](docs/decisions/0004-workspace-sharing-and-revocation.md),
  [0005 projection and indexing](docs/decisions/0005-knowledge-projection-and-indexing.md),
  [0006 retrieval and reranking](docs/decisions/0006-hybrid-retrieval-and-reranking.md)
