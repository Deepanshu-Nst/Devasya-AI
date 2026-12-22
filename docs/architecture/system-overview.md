# System overview

> **M2 update (2026-12-18):** authentication, the workspace/page API, BlockNote + Yjs
> collaboration, the outbox worker and observability now exist. The collab document name is
> `workspace/{uuid}/page/{uuid}` (not the M1 `workspace:<id>:page:<id>`). Current details:
> `authentication.md`, `workspace-data-model.md`, `rls-and-tenant-isolation.md`,
> `collaboration.md`, `event-processing.md`, `observability.md` and `docs/milestones/M2.md`.

Status: M1. Sections marked **(M1)** describe code that exists in the repository;
everything else is the agreed design for later milestones.

## Services

```
 Browser (PWA)
  └─ apps/web  Next.js 16 App Router ............................ Vercel
       │  REST/JSON + SSE (later)            │ WebSocket (Yjs protocol)
       ▼                                      ▼
  apps/api  FastAPI (Python 3.12) ..... Fly.io     apps/collab  Hocuspocus (Node 22) .. Fly.io
   ├─ /health/live, /health/ready (M1)            ├─ GET /health (M1)
   ├─ /api/v1/... domain routes                   ├─ onAuthenticate: fail-closed (M1)
   ├─ agents / retrieval / mcp / auth / llm       └─ load/store Yjs binary state via API-owned
   │  boundaries (M1: interfaces only)               tables (M2)
   ├─ ARQ workers (same package, own process, M2)
   ▼                    ▼
 PostgreSQL 17 + pgvector (Neon)     Redis (queues, rate limits, ephemeral voice state)
 Supabase Auth (JWT issuer)          Supabase Storage (private buckets, signed URLs)
 Observability: Sentry, OpenTelemetry, Langfuse (LLM traces)
```

| Service | Path                        | Responsibility                                                                               | Talks to                                                              |
| ------- | --------------------------- | -------------------------------------------------------------------------------------------- | --------------------------------------------------------------------- |
| Web     | `apps/web`                  | UI shell, editor, command palette, voice client, PWA                                         | API (HTTPS), collab (WSS), Supabase Auth (browser SDK, anon key only) |
| API     | `apps/api`                  | Domain logic, authorisation, retrieval, agents, changesets, MCP server/client, voice gateway | Postgres, Redis, Supabase (JWKS, Storage), LLM/ASR/TTS providers      |
| Workers | `apps/api` (ARQ entrypoint) | Embedding, filing, extraction, daily brief, eval runs                                        | Postgres, Redis, model providers                                      |
| Collab  | `apps/collab`               | Yjs document sync, presence, awareness                                                       | Postgres (document state), auth verification                          |
| ML      | `ml/`                       | Offline training and evaluation, produces versioned artifacts                                | Datasets and artifact storage; never called at request time           |

There is no separate microservice per domain. Shared business logic lives once, in
`apps/api/src/devasya_api`, and the worker process imports it.

## Communication boundaries

- **Web → API:** JSON over HTTPS under `/api/v1`. The web app validates every
  response with zod (M1: `GET /api/v1/health`). Bearer token from Supabase Auth (M2).
- **Web → Collab:** Hocuspocus WebSocket protocol. Document names follow
  `workspace:<workspaceId>:page:<pageId>`. Every connection must authenticate (M2);
  in M1 all connections are rejected.
- **API → Workers:** jobs enqueued in Redis by the transactional outbox relay, never
  directly from request handlers (see `event-pipeline.md`).
- **External AI clients → API:** MCP server exposed by the API (M4), scoped by
  per-user tokens and the same authorisation layer as REST.
- **Errors:** the API returns one envelope for every error,
  `{"error": {"code", "message", "request_id", "details"}}`. Each response carries an
  `X-Request-ID` header that is propagated into logs.

## Repository layout (M1)

```
apps/web         Next.js app (src/app routes, src/features, src/lib, src/stores)
apps/api         FastAPI (src/devasya_api), Alembic (migrations/), tests/
apps/collab      Hocuspocus service (src/), tests/
packages/ui      Design system: tokens (Tailwind 4 CSS variables) + Radix-based components
ml/              uv project: embeddings, auto_filing, entity_resolution, reranking,
                 speech, training, evaluation, src/devasya_ml (shared artifact models)
infra/docker     compose.yaml, Postgres init scripts (roles, extensions)
infra/deployment Fly.io templates and topology notes
docs/            architecture, decisions (ADRs), milestones, product
scripts/         repository scripts (secret scan)
legacy/          frozen pre-M1 prototype, excluded from builds and CI
```

## Frontend architecture (M1)

- App Router with one route per navigation item: `/inbox`, `/pages`, `/databases`,
  `/search`, `/graph`, `/brief`, `/settings`. `/` redirects to `/inbox`.
- `packages/ui` owns design tokens and primitives; `apps/web` owns product features
  under `src/features/*`.
- Server state: TanStack Query. Local UI state (sidebar, command palette): zustand.
- Command palette (Cmd/Ctrl+K) only lists actions that work (navigation, theme).
- Unbuilt features render labelled empty states that state the planned milestone.
- Editor and collaboration are an integration boundary only
  (`apps/web/src/features/editor/`); BlockNote and the Yjs provider arrive in M2.
- PWA: web app manifest in M1; service worker and offline capture in a later milestone.

## Voice architecture (planned, M5)

The browser streams 16 kHz PCM frames over a WebSocket to the API's voice gateway.
The gateway runs Silero VAD to detect speech turns, streams audio to Deepgram for
ASR, sends final transcripts to the agent runtime, and streams the reply through
ElevenLabs TTS back to the browser. Interruption is a first-class event: when VAD
detects user speech during playback, the gateway cancels the in-flight LLM and TTS
tasks (asyncio cancellation with a per-turn cancellation scope) and tells the client
to stop playback. Time to first audio is the tracked latency budget. faster-whisper is
used for batch transcription of uploaded recordings and for local experiments in
`ml/speech`, not on the real-time path.

## Deployment topology (planned)

| Component      | Target                                | Notes                                                         |
| -------------- | ------------------------------------- | ------------------------------------------------------------- |
| Web            | Vercel                                | `NEXT_PUBLIC_*` only; no server secrets in the browser bundle |
| API            | Fly.io app `devasya-api`              | health check `/health/ready`                                  |
| Workers        | Fly.io process group of the API image | ARQ entrypoint (M2)                                           |
| Collab         | Fly.io app `devasya-collab`           | health check `/health`, sticky WebSocket                      |
| Postgres       | Neon                                  | separate migration and application roles                      |
| Redis          | Managed Redis (Upstash or Fly)        | TLS                                                           |
| Auth / Storage | Supabase                              | private buckets only, signed URLs                             |

Templates are in `infra/deployment/`. Local development uses
`infra/docker/compose.yaml` for Postgres and Redis, with apps running on the host.

## Observability (planned, M2+)

Structured JSON logs with request IDs exist in the API and collab service in M1.
Sentry (errors), OpenTelemetry (traces across web → API → workers) and Langfuse
(LLM calls, token usage, cost) are added when the first production path ships.

## Status after M2.1 and M3

Implemented locally: workspace sharing with live revocation (M2.1, [ADR 0004](../decisions/0004-workspace-sharing-and-revocation.md))
and the knowledge engine and Ask ([knowledge-engine.md](knowledge-engine.md), ADRs
[0005](../decisions/0005-knowledge-projection-and-indexing.md) and
[0006](../decisions/0006-hybrid-retrieval-and-reranking.md)). No new service was added: the
collab service projects blocks, the existing ARQ worker embeds them, and the API serves search,
conversations and Ask. Contract: [m3-integration-contract.md](m3-integration-contract.md).
