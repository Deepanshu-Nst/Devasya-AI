# M9 implementation plan: productization and core experience

Source of truth: `docs/PRODUCT_SPEC.md` and `docs/audits/DEVASYA_M1_M8_PRODUCT_REALITY_AUDIT.md` (the "audit"). M9 productizes what exists. It adds no models, agent types, graph algorithms or infrastructure services.

## 1. Baseline (23 Dec 2026)

| Item                   | State                                                                                                                                                                                       |
| ---------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Git                    | Branch `m4-m5-agents-voice`, HEAD `066d24b`, no remote. Untracked: `docs/PRODUCT_SPEC.md` (keep untracked) and `docs/audits/`                                                               |
| API unit tests         | 758 passed, 3 deselected (`uv run pytest -q tests/unit`, 35 s)                                                                                                                              |
| API integration / e2e  | Last full runs (M6–M8 final verification): 471 integration, 70 e2e passed and 2 skipped. Not re-run before changes; nothing changed since                                                   |
| Dev DB                 | Shared by dev and e2e: 23,932 workspaces, 23,142 `example.test` users, no non-test user. Two leftover e2e agent runs exist (`443939a1` waiting_approval, `cef7a067` completed by the audit) |
| Real local config gaps | `apps/api/.env` lacks `COLLAB_INTERNAL_SECRET`, `MCP_ENCRYPTION_KEYS` and all `VOICE_*`. Delegate tools fail with `document_service_unavailable`, Talk is "not available"                   |

## 2. Architecture retained (no rewrites)

- Next.js App Router shell, TanStack Query, the existing `@devasya/ui` components and the BlockNote/Yjs editor.
- FastAPI services: pages, search (hybrid + rerank), Ask (SSE, citations, abstention), changesets (approve/reject/undo through the collab internal apply API), agent runs (LangGraph delegate and supervisor graphs), MCP server/client, voice gateway, graph.
- Collab internal API `/internal/v1/documents/apply`. Its `changeset_id` is an idempotency key; capture reuses it with a `capture-<page_id>` key, so captured text is written exactly once and goes through the same projection → outbox → embedding → graph pipeline as typed text.
- Workers: outbox relay and indexing, agent worker with sweeper.

## 3. Work items, order and dependencies

```
P0-1 config/startup ─┐
P0-2 run deadline    ├─► P0-4 sweeper isolation (migration 0008) ─► P0-5 e2e DB isolation
P0-3 run outcome   ──┘                                   │
                                                         ▼
P1 API: capabilities, capture, recent pages, sample workspace (migration 0008)
      │
      ├─► FE-A: nav, Home + universal composer, Capture, Review, onboarding + sample, copy cleanup
      └─► FE-B: ⌘K content search, Ask states, Delegate auto-routing + outcomes, polish/a11y/perf
                                                         ▼
                              e2e journeys (isolated DB) + performance re-measure + reports
```

### P0 (reliability)

| ID   | Change                                                                                                                                                                                                                                                                                                                                                          | Files                                                                                                                                                    | Acceptance                                                                                                                                                                                                 |
| ---- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| P0-1 | Document every variable in the `.env.example` files with safe dev defaults. Generate and document `COLLAB_INTERNAL_SECRET` (shared API↔collab) and `MCP_ENCRYPTION_KEYS`. Log startup warnings for disabled capabilities. Add `GET /workspaces/{id}/capabilities` (honest availability and reasons). Make `HF_HUB_OFFLINE` the default when the model is cached | `apps/api/.env.example`, `apps/collab/.env.example`, `.env.example`, `core/config.py`, `main.py`, new `api/v1/capabilities.py`, `knowledge/providers.py` | A fresh setup following `.env.example` runs Delegate and Capture; disabled capabilities return `available=false` with an actionable reason; API start makes no Hugging Face request when models are cached |
| P0-2 | Time spent waiting for approval no longer counts against the run deadline: on resume from `waiting_approval`, `deadline_at += now() - waiting_since`, with at least 60 s remaining                                                                                                                                                                              | `agents/store.py` (`_CLAIM_TEMPLATE`)                                                                                                                    | Approve 10 min after the proposal: changeset Applied **and** run Completed                                                                                                                                 |
| P0-3 | Final status from step outcomes: every executed step failed and nothing was proposed → `failed` with `error_code=all_steps_failed`; mixed → `completed` with `result.outcome="partial"`. Step counts go into `result.steps`. The summary lists failure reasons                                                                                                  | `agents/runtime.py` (`_after_graph`), `agents/graph.py`, `domain/agents.py`, frontend run state                                                          | A run whose only step failed is Failed; mixed is "Completed with issues"                                                                                                                                   |
| P0-4 | `agent_runs.queue_name` (migration 0008). The API stamps it at creation and retry; the sweeper and claims only take runs of their own queue. Legacy runs (NULL queue) are not auto-resumed. Queued runs older than `AGENT_QUEUED_MAX_AGE_HOURS` (24) are expired. Add `AGENT_SWEEPER_ENABLED`                                                                   | `agents/store.py`, `agents/service.py`, `workers/agent_settings.py`, `core/config.py`, migration 0008                                                    | A dev worker never picks up e2e runs; the e2e worker never picks up dev runs                                                                                                                               |
| P0-5 | e2e uses its own database `devasya_e2e` (same container) and Redis DB 1. The database is created idempotently and migrated by `scripts/e2e-db.sh`. The Playwright config refuses to start against `devasya`. The LLM is always the local mock server and the API key is always a dummy                                                                          | `apps/web/playwright.config.ts`, `scripts/e2e-db.sh`, `Makefile`                                                                                         | `make e2e` changes no row in `devasya`; no provider host is contacted                                                                                                                                      |

### P1 API (small, reuse-only)

| Endpoint                                                  | Behaviour                                                                                                                                                                                                                                                                                                                                                |
| --------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `GET /api/v1/workspaces/{ws}/capabilities`                | `{ask, delegate, capture, voice, semantic_search, mcp_server}`, each `{available, reason, code}`                                                                                                                                                                                                                                                         |
| `POST /api/v1/workspaces/{ws}/captures`                   | Body `{content (1–100k chars), title?, format: "text"\|"markdown", source: "note"\|"file", file_name?}`. Creates a page with `origin` = `capture`/`import`, writes the blocks through the document service, returns `201 {page_id, title, origin, block_count, created_at}`. Errors: `503 capture_unavailable`, `422 invalid_content`, `403` for viewers |
| `GET /api/v1/workspaces/{ws}/pages/recent?limit=&origin=` | Recently created or updated pages with `origin`                                                                                                                                                                                                                                                                                                          |
| `POST /api/v1/me/sample-workspace`                        | Creates (or returns) the caller's own **separate** sample workspace, `is_sample=true`, named "Sample workspace (demo content)", seeded with clearly labelled synthetic pages. Never touches existing workspaces                                                                                                                                          |
| `DELETE /api/v1/workspaces/{ws}`                          | Only for `is_sample` workspaces owned by the caller (`409 not_sample_workspace` otherwise), through a SECURITY DEFINER function                                                                                                                                                                                                                          |
| Schema additions                                          | `WorkspaceSummary.is_sample`, `PageNode.origin`, `AgentRun.result.outcome/steps`                                                                                                                                                                                                                                                                         |

Migration **0008** (`0008_productization`): `agent_runs.queue_name text NULL` + index, `pages.origin text NULL CHECK (origin IN ('capture','import','sample'))`, `workspaces.is_sample boolean NOT NULL DEFAULT false`, `app_security.delete_sample_workspace(uuid, uuid)`, and grants. Downgrade drops these. Backup before applying: `pg_dump -Fc` to `~/devasya-m9/backup/devasya-pre-0008.dump`.

### P1 frontend

| Stream | Scope                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| ------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| FE-A   | Navigation (Home, Capture, Pages, Ask, Agents, Review; Search via ⌘K; Graph, Talk and Settings secondary). `/home` as landing (`/`, post sign-in, PWA). Home: greeting, Talk/Ask/Delegate explanation, universal composer (Ask / Capture / Delegate / attach `.md` `.txt` / mic when voice is available), recent pages, pending review, recent activity, first-run guidance, sample workspace. Capture page. Review page. Remove all milestone copy; `/databases` and `/brief` leave the nav and show a neutral "not available" page |
| FE-B   | ⌘K content search (existing `POST /search`) with keyboard navigation and previews. Ask: empty-workspace guidance and retrieval failures vs abstention. Delegate: automatic workflow routing (`features/workflows/route-task.ts`), picker under "Advanced", accurate outcome display (failed / partial). Polish: graph search width, editor a11y labels, RAI scroll region, developer artefacts out of user views, human voice names, editor dynamic-import chain                                                                     |

## 4. Testing strategy

- **Backend:** unit tests for the deadline arithmetic, outcome derivation and router-independent helpers. Integration tests (real Postgres, Redis, collab where needed) for delayed approval, failed-only and mixed runs, cancellation, retry, worker restart, duplicate delivery, queue isolation, capture, recent pages, sample create/delete, capabilities. Focused runs only; one full API suite at the end.
- **Frontend:** vitest for new components and helpers; typecheck and lint.
- **e2e:** new `m9-journeys.spec.ts` covering the 13 journeys against the **isolated** DB, with mock auth and mock LLM clearly labelled. Existing specs updated where the nav and landing changed.
- **Performance:** re-run the audit's `perf.mjs` (production build) and compare.

## 5. Risks and rollback

| Risk                                                  | Mitigation / rollback                                                                                                                 |
| ----------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------- |
| Migration 0008 on the shared dev DB                   | Additive columns only, backup first, downgrade tested with `make migrate-roundtrip`                                                   |
| Legacy runs no longer auto-resume (`queue_name` NULL) | Intended: they belong to unknown environments. Users can still retry from the UI (retry stamps the queue)                             |
| Capture writes content without a changeset            | It is user-authored content, not AI output (rule 6 covers AI edits). It uses the same idempotent apply path and a provenance `origin` |
| Sample deletion                                       | Limited to `is_sample` workspaces owned by the caller. `is_sample` can only be set by the sample endpoint at creation                 |
| Nav and landing changes break existing e2e specs      | Specs are updated in the same milestone; old routes keep working (`/inbox` = Capture, `/delegate` = Agents)                           |
| Auto-routing picks the wrong workflow                 | Deterministic rules with tests. The choice is shown ("Devasya will …") and can be changed under Advanced                              |
