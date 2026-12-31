# ADR 0001: Technology stack and repository layout

- Status: Accepted
- Date: 2026-12-18
- Milestone: M1

## Context

Devasya is an AI-native workspace (capture, self-organising pages, grounded Q&A,
agents with reviewable changesets, real-time voice, MCP). The repository previously
held a single Next.js + FastAPI prototype at the root with known structural problems
(see `docs/milestones/M1.md`, "Repository assessment"). M1 sets the foundation that
later milestones build on.

## Decision

### Repository layout

A single monorepo:

| Path          | Contents                                                | Tooling         |
| ------------- | ------------------------------------------------------- | --------------- |
| `apps/web`    | Next.js App Router frontend                             | pnpm, Turborepo |
| `apps/collab` | Hocuspocus/Yjs collaboration service                    | pnpm, Turborepo |
| `apps/api`    | FastAPI API, Alembic migrations, future ARQ workers     | uv              |
| `packages/ui` | Design system (shadcn/ui-style components on Radix)     | pnpm            |
| `ml/`         | Training and evaluation pipelines (separate uv project) | uv              |
| `infra/`      | Docker Compose for local dev, deployment templates      | Docker, Fly.io  |
| `docs/`       | Architecture, ADRs, milestones, product                 | Markdown        |
| `legacy/`     | Frozen pre-M1 prototype, excluded from builds           | none            |

JavaScript workspaces are orchestrated by Turborepo; Python projects are driven by
`uv` directly, and the root `Makefile` runs both. The API and ML pipelines are separate
uv projects so PyTorch never enters the API's dependency graph or container image.

ARQ background workers will live inside `apps/api` (same package, different
entrypoint) because they share the domain services, models and database layer. A
separate service would duplicate that code.

### Versions (pinned through `pnpm-lock.yaml` and `uv.lock`)

| Area            | Choice                                            | Version                                   |
| --------------- | ------------------------------------------------- | ----------------------------------------- |
| Runtime         | Node.js                                           | 22.x (22.22.1 locally, engines `>=22.12`) |
| Package manager | pnpm / Turborepo                                  | 10.20.0 / 2.11.17                         |
| Frontend        | Next.js / React                                   | 16.5.3 / 19.3.1                           |
| Language        | TypeScript                                        | 5.9.3                                     |
| Styling         | Tailwind CSS                                      | 4.3.5                                     |
| UI primitives   | radix-ui (unified) / cmdk / lucide-react          | 1.9.1 / 1.1.1 / 1.94.0                    |
| Animation       | motion                                            | 15.0.3                                    |
| State           | zustand / TanStack Query                          | 5.1.0 / 5.108.8                           |
| Validation      | zod                                               | 4.6.7                                     |
| JS lint/test    | ESLint / Vitest / Playwright                      | 9.39.5 / 5.1.2 / 1.66.1                   |
| Collaboration   | @hocuspocus/server / yjs                          | 4.11.0 / 13.6.33                          |
| Python          | CPython / uv                                      | 3.12 / 0.14.0                             |
| API             | FastAPI / Uvicorn                                 | 0.168.3 / 0.58.0                          |
| Models          | Pydantic / pydantic-settings                      | 2.14.4 / 2.16.4                           |
| Database        | SQLAlchemy (async) / asyncpg / Alembic / pgvector | 2.0.59 / 0.32.0 / 1.20.1 / 0.5.1          |
| Cache/queue     | redis-py                                          | 8.2.1                                     |
| Python quality  | Ruff / mypy / pytest                              | 0.17.8 / 2.5.0 / 9.2.0                    |

Version notes:

- **TypeScript 5.9.3, not 7.x.** `typescript-eslint` 8.76 and `eslint-config-next`
  16.5.3 require `typescript <6.1`. TypeScript 7 (the native port) is the npm
  `latest` tag but the lint toolchain does not support it yet.
- **ESLint 9.39, not 10.x.** `eslint-plugin-react` (pulled in by `eslint-config-next`)
  declares `eslint ^9.7` as its newest supported major.
- **Next.js 16.5.3** is the current `latest` dist-tag. Canary, preview and RC tags are
  not used.

### Deferred dependencies

The stack in the product brief includes libraries that M1 does not exercise. Each is
installed in the milestone that first uses it, so no unused dependency ships:

| Library                                                | Planned milestone          | Where                                 |
| ------------------------------------------------------ | -------------------------- | ------------------------------------- |
| BlockNote, Yjs client, @hocuspocus/provider            | M2 (workspace core)        | `apps/web`                            |
| Supabase JS / JWT verification                         | M2                         | `apps/web`, `apps/api`, `apps/collab` |
| ARQ (outbox relay and workers)                         | M2                         | `apps/api` (worker entrypoint)        |
| Sentry, OpenTelemetry                                  | M2                         | all services                          |
| Groq SDK, Sentence Transformers, cross-encoder         | M3 (Ask)                   | `apps/api`, `ml/`                     |
| LangGraph, OpenAI SDK, Langfuse                        | M4 (Organize and delegate) | `apps/api`                            |
| Official MCP Python SDK (`mcp`)                        | M4                         | `apps/api`                            |
| Deepgram, ElevenLabs, Silero VAD, faster-whisper       | M5 (Voice)                 | `apps/api`, `ml/speech`               |
| PyTorch, LightGBM, HF Transformers/Datasets (training) | M6 (ML depth)              | `ml/` extras                          |

Milestones follow the roadmap phases in `docs/PRODUCT_SPEC.md` §8: M2 workspace core,
M3 Ask, M4 organize and delegate, M5 voice, M6 ML depth, M7 polish.

## Consequences

- One lockfile per ecosystem keeps installs reproducible (`--frozen-lockfile`,
  `uv sync --locked` in CI).
- The legacy prototype is preserved but quarantined; features are ported with tests.
- Two Python projects mean two lockfiles to keep current. The isolation of heavy ML
  dependencies is worth that cost.
- Upgrading to TypeScript 7 or ESLint 10 is blocked on upstream lint tooling and
  should be revisited each milestone.
