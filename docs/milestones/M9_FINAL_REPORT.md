# M9 final report: productization and core experience

_23 Dec 2026. Branch `m4-m5-agents-voice`, on top of `066d24b`. Nothing was committed, pushed or deployed._

M9 turns the M1–M8 capabilities into one workspace: a Home with a single composer, Capture, Pages, Ask, Agents and Review, plus a ⌘K search that searches content. It also fixes the reliability bugs found by the audit (`docs/audits/DEVASYA_M1_M8_PRODUCT_REALITY_AUDIT.md`). No new model, agent type, graph algorithm or service was added.

**How the evidence was gathered.** Every browser journey below ran against real local infrastructure:

- Next.js production build, API, Postgres, Redis and the collab document service.
- The outbox worker and the agent worker.
- Local bge-small embeddings and the local cross-encoder reranker.

Two parts were **simulated**:

- **Sign-in:** a mock Supabase Auth server stands in for Google.
- **LLM:** a mock OpenAI-compatible server. Ask echoes the top evidence; agents follow `[[agent:…]]` directives.

These results therefore show that the product works end to end. They say **nothing about answer or agent quality**.

---

## 1. What was implemented

### Reliability (Phase 1)

| Audit finding                                                        | Fix                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     | Files                                                                                                                                               |
| -------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------- |
| A local setup silently broke Delegate and Talk                       | Startup now logs every disabled capability, naming the setting (never its value). `GET /workspaces/{id}/capabilities` reports availability with an actionable reason. `make doctor` checks the configuration. `make dev-secrets` generates `COLLAB_INTERNAL_SECRET` (same value for the API and collab) and `MCP_ENCRYPTION_KEYS` into the git-ignored `.env` files; it never overwrites or prints a value. `.env.example` documents the M9 settings, which features need the document service, and how to enable voice | `core/config.py`, `main.py`, `api/v1/workspace_home.py`, `cli/doctor.py`, `scripts/dev-secrets.sh`, `apps/api/.env.example`, `Makefile`             |
| Hugging Face Hub requests at every start                             | `MODEL_HUB_ACCESS=auto` loads pinned models from the local cache when they are there (file-level check, so partial snapshots work)                                                                                                                                                                                                                                                                                                                                                                                      | `knowledge/providers.py`                                                                                                                            |
| C2: approving more than 5 minutes after a run started failed the run | Time spent waiting for approval no longer counts toward the deadline. A resumed run keeps its unused time, with at least `AGENT_RESUME_MIN_SECONDS`                                                                                                                                                                                                                                                                                                                                                                     | `agents/store.py`                                                                                                                                   |
| C3: a run whose only step failed showed "Completed"                  | The outcome now comes from the step results. If every executed step failed and nothing was proposed, the run is `failed` / `all_steps_failed`, keeps its report, and gives a readable reason. A run with both successes and failures is `completed` with `result.outcome = "partial"`. `result.steps` holds the counts                                                                                                                                                                                                  | `agents/outcome.py`, `agents/runtime.py`, `agents/graph.py`, `domain/agents.py`                                                                     |
| S1: the sweeper ran other environments' runs on your Groq key        | Migration 0008 adds `agent_runs.queue_name`. The API stamps it on every run. Workers claim, sweep and expire only runs on their own queue. Runs created before M9 have no queue and are never resumed automatically; a user retry or approval adopts them into the current queue. Queued runs older than `AGENT_QUEUED_MAX_AGE_HOURS` fail as `expired`. The sweeper can be turned off with `AGENT_SWEEPER_ENABLED`                                                                                                     | `agents/store.py`, `agents/jobs.py`, `agents/service.py`, `services/changesets.py`, `workers/agent_settings.py`, migration `0008_productization.py` |
| S2: e2e tests wrote into the shared dev DB                           | e2e now runs on its own database `devasya_e2e` (created and migrated by `scripts/e2e-db.sh`; `make e2e` runs it first) and on Redis DB 1, with its own agent queue, the mock LLM and a dummy API key for every server. The Playwright config refuses to start against any other database                                                                                                                                                                                                                                | `apps/web/playwright.config.ts`, `scripts/e2e-db.sh`, `scripts/scratch-db.sh`, `e2e/support/*`                                                      |

### Product (Phases 2–5)

- **Navigation.**
  - Primary items: Home, Capture, Pages, Ask, Agents, Review (with a pending count).
  - Secondary items: Search (opens ⌘K), Knowledge graph, Talk.
  - Settings is pinned at the bottom.
  - Databases, Daily Brief and Responsible AI left the nav. Their routes still work: Responsible AI is linked from Settings, and `/databases` and `/brief` say plainly that the feature isn't available.
  - No milestone wording is left anywhere a user can see it (checked by unit tests and the e2e shell spec).
- **Landing.** `/`, sign-in and the PWA start URL all go to `/home`.
- **Home** has five parts:
  - a greeting with a one-line explanation of Talk, Ask and Delegate;
  - the universal composer;
  - "Needs your review" (pending changesets);
  - "Recent pages";
  - "Recent activity" (agent runs and captures).

  First-run guidance appears for an empty workspace with three actions: Capture a note, Create a page, Explore the sample workspace.

- **Universal composer.** The user types once and picks Ask, Capture or Delegate. The choice is inferred from the wording, but an explicit choice always wins.
  - **Delegate** routes to an existing workflow automatically (`features/workflows/route-task.ts`) and explains what will happen ("Devasya will…"). Workflow names are never shown.
  - **Attach** accepts `.md`, `.markdown` and `.txt` files.
  - **Mic** links to Talk only when voice is available.
  - Unavailable actions are disabled and show the server's reason. Nothing can be submitted until the workspace has loaded.
- **Capture** (`POST /workspaces/{id}/captures`):
  - Text and Markdown notes, plus `.md`/`.txt` import, each become a page with provenance (`pages.origin` = `capture` or `import`).
  - Content is written through the existing collab document service, using a deterministic key so it is applied at most once. It is then indexed like any typed text.
  - If the document service is down, the empty page is removed and the user sees an actionable `503`.
  - The Capture page lists captured and imported pages.
- **Review** (`/review`): changesets waiting for review and recently decided ones. Each row links to the existing review screen with its diff, Approve/Reject and Undo.
- **⌘K** searches content:
  - Hybrid search through the existing `POST /search`, with highlighted previews and deep links to the block.
  - Page-title matches.
  - Actions: New page, Ask "…", Delegate "…".
  - Full keyboard navigation.
- **Ask:**
  - `/ask?q=` starts a question from the composer.
  - An empty workspace gets guidance on adding pages first.
  - Retrieval and provider failures are worded differently from an honest "not enough information" answer.
  - Rank and score are hidden; the graph toggle moved under "Options".
- **Agents:**
  - Page title "Agents"; tasks are routed to a workflow automatically, and the manual picker sits under "Advanced".
  - Outcomes are truthful: "None of the steps succeeded" with reasons, or "Completed with issues".
  - Steps have readable names ("Searched the workspace"), and raw JSON is behind "Technical details".
- **Sample workspace** (`POST /me/sample-workspace`):
  - A **separate** workspace (`workspaces.is_sample`), named "Sample workspace (demo content)".
  - It holds four synthetic pages, each starting with "Demo content: …". It never touches the user's own workspaces.
  - A persistent banner and a "Sample" badge show when it is active.
  - "Remove" hides it (`DELETE /workspaces/{id}` is allowed for sample workspaces only). Removal is reversible and deletes nothing.
- **Polish:**
  - The graph search input layout is fixed, and version badges moved under "Details".
  - Talk shows human voice names ("Heart (American English, female)") grouped by language.
  - The editor and Responsible AI accessibility problems are fixed.
  - The CSP console error is gone: `get-nonce` now receives the per-request nonce.
  - The editor loads through one dynamic import instead of two in sequence.
  - The model warm-up now scores a full batch.

### Migration 0008 (applied to the dev DB after a backup)

The migration is additive only:

- `agent_runs.queue_name`
- `pages.origin` (with a CHECK constraint)
- `workspaces.is_sample` and `sample_dismissed_at` (with CHECK constraints and one sample per owner)
- two indexes
- column grants

Rollback: `alembic downgrade 0007`. Backup: `~/devasya-m9/backup/devasya-pre-0008.dump`. `make migrate-roundtrip` passes.

---

## 2. User journeys (end to end)

File: `apps/web/e2e/m9-journeys.spec.ts`, run as first-time user "Erin", with mock auth and the mock LLM.

| #     | Journey                                   | Result                                                                                                           |
| ----- | ----------------------------------------- | ---------------------------------------------------------------------------------------------------------------- |
| 1     | New user opens Devasya and understands it | Lands on `/home`: "Welcome, …", Talk/Ask/Delegate explained, no milestone text                                   |
| 2     | Onboarding                                | Panel with three real first actions; dismissal is remembered per user                                            |
| 3     | Text capture                              | Composer → Capture → "Saved as a new page" → the page shows the text                                             |
| 4     | Create and edit a page                    | Pages → create → title → type → synced                                                                           |
| 5     | Search for it                             | ⌘K hybrid search finds the block and opens it (after collab projection and indexing)                             |
| 6     | Ask with citations                        | Composer → Ask → `/ask` → answer with a citation chip and the source page                                        |
| 7     | Honest abstention                         | "Not enough information", no citations                                                                           |
| 8–9   | Delegate with accurate progress           | Composer → Delegate (routed automatically) → run page → `waiting_approval`, "Proposed a change"                  |
| 10–11 | Review and approve                        | The change appears in "Needs your review" on Home and on `/review` → Approve → Applied → the text is on the page |
| 12    | Undo                                      | Undo → confirm → Reverted → the text is gone from the page                                                       |
| 13    | Back to Home                              | Recent activity shows the run, Recent pages shows the page, nothing is pending                                   |
| +     | Markdown file import                      | Capture page → import `.md` → saved and listed                                                                   |
| +     | Sample workspace                          | Explore → banner and badge → sample pages → Remove → back to the own workspace                                   |

Separate checks:

- **Workspace isolation:** `test_tenant_isolation.py` and the e2e `security.spec.ts` pass. The new endpoints return 404 to non-members (`test_workspace_home_m9.py`).
- **Voice with configured providers:** `talk.spec.ts` passes with real local faster-whisper, Kokoro and Silero on synthetic audio. In the real `apps/api/.env` voice is still disabled, and Talk and the composer say so.
- **External MCP:** `integrations.spec.ts` and `mcp.spec.ts` pass against the official TypeScript SDK test server. Claude Desktop, Cursor and ChatGPT remain **unverified**.
- **No unintended provider calls:** every e2e server uses the mock LLM URL and a dummy key. The dev database row counts were identical before and after each full e2e run (23,934 workspaces; 24,382 users; 1,145 agent runs; 29,011 pages).

---

## 3. Tests

| Suite                                                      | Before M9                            | After M9                                                                                                                                                                                                                                                                                                                                                                                                   |
| ---------------------------------------------------------- | ------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| API unit                                                   | 758 passed                           | **772 passed** (`test_m9_units.py`: outcome, capture parsing, Hub cache policy, startup diagnostics)                                                                                                                                                                                                                                                                                                       |
| API integration (isolated `devasya_e2e`)                   | 471 passed (shared dev DB)           | **494 passed**. New: `test_agent_lifecycle_m9.py` (13 tests: delayed approval, failed-only, mixed, pending proposal, duplicate delivery, queue isolation, legacy adoption, expiry) and `test_workspace_home_m9.py` (10 tests through the real collab service: capabilities, capture/import, failure cleanup, recent pages, sample create/restore/remove/isolation). Role audit updated for the 0008 grants |
| Web unit (vitest)                                          | –                                    | **476 passed** (68 files)                                                                                                                                                                                                                                                                                                                                                                                  |
| Collab                                                     | –                                    | 268 passed                                                                                                                                                                                                                                                                                                                                                                                                 |
| `make check` (secrets, lint, typecheck, unit tests, build) | –                                    | exit 0                                                                                                                                                                                                                                                                                                                                                                                                     |
| e2e (isolated `devasya_e2e`, mock auth, mock LLM)          | 70 passed, 2 skipped (shared dev DB) | **74 passed, 2 skipped** (`make e2e`, 2.6 min; the skips are the opt-in screenshot specs). Includes the 3 new M9 journey tests                                                                                                                                                                                                                                                                             |
| `make migrate-roundtrip`                                   | OK                                   | OK (includes the 0008 downgrade)                                                                                                                                                                                                                                                                                                                                                                           |

One existing test asserted the old C3 bug (`test_non_idempotent_tool_is_never_retried` expected "completed"). It now expects `failed` / `all_steps_failed`. Existing e2e specs were updated for the new navigation, headings, readable step names, the "Advanced" workflow picker and the "Options" disclosure in Ask.

---

## 4. Performance: before and after

Same method as the audit: production build, cold browser context per route, cache disabled, localhost, mock LLM.

| Metric                                          | Audit (before)                 | M9 (after)                                                                                   |
| ----------------------------------------------- | ------------------------------ | -------------------------------------------------------------------------------------------- |
| API start → models ready                        | ≈13.3 s                        | **5.2–5.4 s**                                                                                |
| Hugging Face Hub requests at API start          | 6 (reranker) + embedder checks | **0**                                                                                        |
| First search after start                        | 3,129 ms                       | **237 ms** (then 83–174 ms)                                                                  |
| Route first contentful paint                    | 32–72 ms                       | 32–56 ms                                                                                     |
| JS per route (cold)                             | 447–471 KB                     | 456–480 KB                                                                                   |
| Page editor route JS / editor ready             | 807 KB / 707 ms                | 813 KB / 680 ms                                                                              |
| Client-side navigation                          | 31–68 ms                       | 25–52 ms                                                                                     |
| API requests on a cold load of the landing page | 5 (static Inbox)               | 13 (Home loads bootstrap, capabilities, pending changesets, runs, recent pages and the tree) |
| axe WCAG 2 A/AA violations                      | editor 2, Responsible AI 1     | **0 on all 12 routes checked**                                                               |
| Browser console errors on the journeys          | 1 (CSP inline style)           | **0**                                                                                        |

The dev server (`next dev`) still ships about 2 MB of JS per route and compiles on first visit, as measured in the audit. Use `pnpm build && pnpm start` when judging speed. Bundle size was not reduced in M9: the editor chunk (Mantine, ProseMirror and emoji data) is unchanged.

---

## 5. Still unavailable (deliberately hidden or not built)

- **Databases** (table, board and calendar views) and the **Daily Brief**: not built. They are hidden from navigation, and their routes say so honestly.
- **Automatic organisation:**
  - Captures become pages but are not auto-filed onto existing pages.
  - "Living pages" exist only as the manual maintenance workflow (Agents → Advanced).
  - Nothing runs automatically on new content.
- **Rich import:** only `.md`, `.markdown` and `.txt`, read in the browser. There is no PDF or Office import, no object storage, no web clipper and no email-in.
- **Workspace creation and rename UI:** not added. Each user has their personal workspace plus the optional sample.

## 6. Known limitations

- **AI quality is unverified in the product.** Ask quality rests on 16 live Groq questions run through the evaluation CLI. Agents and multi-agent workflows have never run against a real LLM. The automatic workflow routing is a deterministic keyword rule; it is tested but has not been evaluated on real tasks.
- **Your real local setup still needs one command.** `apps/api/.env` and `apps/collab/.env` lack `COLLAB_INTERNAL_SECRET`. I did not edit your env files. Run `make dev-secrets`, restart the API, collab and the agent worker, then check with `make doctor`. Voice also needs `uv sync --extra speech` and `VOICE_ASR_PROVIDER=local`/`VOICE_TTS_PROVIDER=local`.
- **Sign-in:** real Google/Supabase sign-in is still untested (e2e uses mock auth).
- **Graph:** extraction is still the heuristic (audit C6: verbs read as names, people missed). Not changed in M9.
- **Integration tests** still default to the shared dev DB unless the `DATABASE_URL` variables are overridden. The M9 runs used `devasya_e2e`. Only e2e has a built-in guard.
- **Legacy runs:** `443939a1` (waiting for approval, no queue) will now resume only after an explicit decision.
- **Possible flaky test:** `test_voice_delegate.py::test_ambiguous_answer_reasks_and_never_approves` failed once in a batch and passed on rerun.
- **Palette re-query:** during development the ⌘K palette sometimes kept showing an earlier result when it was reopened with the same query. Its search cache now goes stale immediately (`staleTime: 0`); the journey test waits for indexing before searching.
- **Home cost:** Home issues more requests per cold load than the old static Inbox (13 against 5). Each request is small (8–90 ms locally), but they could be combined into one Home endpoint later.

## 7. Remaining production-readiness requirements

1. Live evaluations against Groq (needs your approval): agents and workflows on 20–50 tasks, plus the remaining Ask questions.
2. A real Google OAuth sign-in against the Supabase project.
3. Deployment (HTTPS, a public MCP URL), GitHub CI execution, and checking Sentry delivery.
4. Test remote MCP clients (Claude Desktop, Cursor).
5. Voice with a physical microphone and human speech.
6. Isolate integration tests by default, and clean the shared dev DB of about 23k test workspaces (a destructive operation that needs your decision).
7. Graph extraction quality (audit P1-7) and editor bundle size (audit P2-3).

**Final e2e run:** `make e2e` → 74 passed, 2 skipped. Dev database row counts unchanged before and after.
