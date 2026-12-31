# Devasya M1–M8 product reality audit

_Audit date: 22–23 Dec 2026. Branch `m4-m5-agents-voice`, HEAD `066d24b`. Audit only: no application code, configuration, migration or git state was changed._

## 0. How this audit was done, and what it could not see

**Runtime evidence.** I ran the whole stack locally and drove it with scripted Playwright sessions acting as brand-new users:

- **Web:** production build (`next build` + `next start`), and `next dev` for comparison.
- **Backend:** API, outbox worker, agent worker and collab server.
- **Models:** real local models for embeddings (bge-small), the reranker (MiniLM cross-encoder), ASR (faster-whisper), TTS (Kokoro) and VAD (Silero).

**Simulated parts.** Two parts of the stack were simulated, and every finding that depends on them says so:

| Part           | What I used instead                                                                                                                                              | Why                                                                     |
| -------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------- |
| Authentication | The repo's mock Supabase server (`apps/web/e2e/support/mock-auth-server.ts`). The real sign-in page and PKCE callback were still used; only Google was replaced. | I have no credentials for the real Supabase project and Google account. |
| LLM            | The repo's mock OpenAI-compatible server (`apps/web/e2e/support/mock-llm-server.ts`).                                                                            | You had not approved live Groq calls.                                   |

**What the mock LLM means for the evidence.** The mock answers Ask by echoing the top retrieved evidence. It only gives agents a plan when the prompt contains scripted directives such as `[[agent:append <pageId> | …]]`. My in-app runs therefore prove the **plumbing** (UI → API → worker → DB → collab → UI). They do **not** prove answer or agent **quality**. The only live-LLM evidence is the Groq Ask evaluation from 22 Dec: 5 + 11 questions, run through the evaluation CLI rather than the UI.

**A second pass with the real local config.** I also re-ran Delegate and Talk with the configuration gaps of the real `apps/api/.env` (variable names only were read). That configuration is what you get from `make dev-*`.

**Data touched:**

- New data went into the shared dev database under mock users "Dave Tester" and "Bob Tester" (`@example.test`). This included one page "Project Atlas", a few conversations and agent runs, and two MCP tokens, which were revoked.
- One leftover e2e run (`cef7a067…`, owned by an `example.test` user, status `planning`) was picked up by the agent worker's global sweeper and completed against the **mock** LLM. No provider quota was used.
- Nothing was deleted, reset or migrated. All services were stopped at the end.

**Raw evidence (outside the repo):** `~/devasya-audit/`

| Path                                          | Contents                                                         |
| --------------------------------------------- | ---------------------------------------------------------------- |
| `crawl-fresh.json`                            | Every route as a new user: text, controls, API calls, timings    |
| `journeys.json`                               | Core journeys                                                    |
| `perf-prod.json`, `perf-dev.json`             | Cold-load and client-navigation timings                          |
| `late-approve.log`                            | Late-approval bug reproduction                                   |
| `screens/*.png`                               | 30 screenshots                                                   |
| `frontend.md`, `backend.md`, `docs-claims.md` | Static inventories with file:line references, used for §3, §6–§8 |

---

## 1. Executive verdict

Devasya today is a **well-engineered single-player notes editor** with three things that work: grounded Ask with citations, a solid AI-change review screen, and an MCP server. Around them sit a set of milestone features that are partly wired, hard to discover, or switched off in the configuration you actually run. A stranger could not use it as an AI workspace without help.

The headline problems:

1. **The first screen a new user sees is a placeholder.** `/` and every sign-in land on `/inbox`, which shows "Planned for M4", four disabled buttons labelled "Coming in M4/M5", and "Capture actions are disabled until they are built" (`apps/web/src/features/inbox/inbox-view.tsx:24-49`). See screenshot `fresh-01-after-signin.png`.
2. **The core promise does not exist: "Talk. It organizes what you said", the workspace that keeps itself up to date.** There is no capture, no file upload, no auto-filing, no daily brief and no automatic living page. None of these has a single line of backend code (backend.md §12–13). The only way information enters Devasya is by typing into a page editor.
3. **Two nav items are scaffolds and two more pages carry stale milestone copy.** Databases says "Planned for M2" and Daily Brief says "Planned for M7". Settings says "Everything else is planned", and the Inbox copy is stale because voice already exists.
4. **In your real local configuration, Delegate cannot change a page and Talk cannot start.**
   - `COLLAB_INTERNAL_SECRET` is unset, so every page read or write tool fails with `document_service_unavailable`.
   - `VOICE_ASR_PROVIDER` and `VOICE_TTS_PROVIDER` default to `disabled`.
   - Both failures were reproduced (§5, J8 and J12).
5. **The agent runtime has real correctness bugs that a user would hit.** Approving a change more than 5 minutes after the run started applies the change but marks the run **Failed (limit_timeout)**. A run whose every step failed is shown as **Completed**. The sweeper re-runs other environments' runs, including e2e test runs, against your Groq key. All three were reproduced.
6. **Performance on a production build is good.** Client navigation takes 30–70 ms and first contentful paint is 32–72 ms. The slowness you feel comes from the dev server (about 2 MB of JS per route, against 450 KB in production), a 13 s API cold start, and the first request after start (3.1 s for the first search). It does not come from React rendering.
7. **Everything AI beyond Ask has only ever been run against scripted LLMs.** That covers agents, multi-agent workflows, voice answers and LLM graph extraction (docs-claims.md: "No real LLM was used in M4–M8").

**Is it a usable product today?** No. It is a usable **demo** of grounded Q&A over hand-written pages, plus reviewed AI edits, for someone who already knows where to click and has configured the environment correctly.

---

## 2. Actual application architecture

```
Browser (Next.js 16.5 App Router, React 19, TanStack Query, BlockNote+Mantine editor)
  ├─ REST + SSE-over-fetch ──► FastAPI (apps/api)  /api/v1/*, /mcp (MCP Streamable HTTP)
  ├─ WebSocket (Yjs) ────────► Hocuspocus collab (apps/collab) ──► page_documents (Yjs) → blocks projection
  └─ WebSocket (PCM16) ──────► FastAPI voice gateway (VAD → ASR → Ask/agent → TTS)

FastAPI ──► Postgres 16 + pgvector (RLS, 3 DB roles)          Redis (ARQ queues, rate limits, voice tickets)
  ├─ Outbox worker (make dev-worker): outbox relay → embed changed blocks, heuristic graph extraction;
  │     crons: run_graph_merges (every minute), run_retention (daily 03:17)
  └─ Agent worker (make dev-agent): LangGraph delegate graph + supervisor multi-agent graph,
        Postgres checkpointer, AgentSweeper (auto-resumes ANY claimable run in the DB)
Model layer: LLM = Groq/OpenAI/Gemini/openai_compatible (default disabled); local bge-small, MiniLM
cross-encoder, optional NLI (off), optional classifier (off), faster-whisper, Kokoro, Silero.
```

- **Tables:** 30 public tables (migrations 0001–0007; backend.md §4). There is **no table** for inbox items, files or attachments, databases or rows, briefs, or decisions.
- **Endpoints with no frontend caller** (backend.md §2):
  - `GET/POST /workspaces`, `GET /workspaces/{id}`, `GET /me`
  - `POST /conversations`
  - `POST /graph/query`, `POST /graph/rebuild`
  - the changeset list (`listChangesets` exists in `features/changesets/use-changesets.ts:33-43` but is never rendered)

---

## 3. Complete route inventory

Measured as new user "Dave Tester" on the production build, 1440×900 (`crawl-fresh.json`). "Loads" means HTTP 200 and the main heading renders. Every route sits behind the `(app)` layout's `getClaims()` check and the `POST /me/bootstrap` gate.

| Route                          | In nav         | Loads                                         | Meaningful content                                                                                                      | Working interactions                              | Tells user what to do                                 | Config dependency                                        | Placeholder / milestone copy                                                                                                  |
| ------------------------------ | -------------- | --------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------- | ----------------------------------------------------- | -------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------- |
| `/`                            | –              | → 307 `/sign-in` or `/inbox`                  | –                                                                                                                       | –                                                 | –                                                     | –                                                        | –                                                                                                                             |
| `/sign-in`                     | –              | yes (195 ms)                                  | Tagline "Talk. Ask. Delegate." and a Google button only                                                                 | yes                                               | barely; no product explanation                        | Supabase env, else the button is disabled                | –                                                                                                                             |
| `/inbox` (**default landing**) | #1             | yes                                           | **No.** Static server component, no API calls                                                                           | **None.** 4 disabled buttons                      | Explains a future feature                             | –                                                        | **"Planned for M4", "Coming in M4/M5", "Capture actions are disabled until they are built"**                                  |
| `/pages`                       | #2             | yes                                           | Empty state, then the page list                                                                                         | Create page                                       | yes ("Create your first page")                        | collab URL                                               | –                                                                                                                             |
| `/pages/[id]`                  | tree           | yes (editor ready in 707 ms prod, 1.74 s dev) | BlockNote editor, real-time collab, offline cache                                                                       | yes: type, save, rename, move, archive            | adequate                                              | collab server, `NEXT_PUBLIC_COLLAB_URL`                  | –                                                                                                                             |
| `/databases`                   | #3             | yes                                           | **No**                                                                                                                  | none                                              | "not built yet"                                       | –                                                        | **FeatureScaffold "Planned for M2"**                                                                                          |
| `/ask`, `/ask/[id]`            | #4             | yes                                           | Composer, conversation list                                                                                             | Ask, stream, stop, delete, citations, source jump | yes                                                   | LLM provider, embeddings                                 | "Use knowledge graph (workspace default)" checkbox exposes internals                                                          |
| `/delegate`                    | #5             | yes                                           | 5 workflow radios (Delegate / Research / Plan & execute / Maintenance / Complex), composer, run history                 | Submit, open run                                  | partly; 5 workflows with no guidance on which to pick | LLM, agent worker, **collab internal secret**            | –                                                                                                                             |
| `/delegate/runs/[id]`          | link           | yes                                           | Plan, progress log, tool table, result, proposed changes                                                                | Cancel, retry, review link                        | yes                                                   | as above                                                 | Raw tool names, raw `JSON.stringify` of subtask output (`workflows/execution-trace.tsx:113-114`)                              |
| `/delegate/changesets/[id]`    | link           | yes                                           | Diff, operations, history                                                                                               | Approve / Reject / Undo, all working              | **yes, best screen in the app**                       | collab internal secret                                   | "Operations" block list is developer-facing                                                                                   |
| `/talk`                        | #6             | yes                                           | Mode, hands-free or push-to-talk, a 55-entry voice list of raw Kokoro ids (`af_alloy`…`zm_yunyang`), sensitivity slider | Start/stop, mute, interrupt, replay               | yes                                                   | **VOICE_ASR/TTS providers (unset in your .env)**         | Provider names shown ("Speech recognition: local")                                                                            |
| `/search`                      | #7             | yes                                           | Query box, Hybrid/Keyword/Semantic radios                                                                               | Search, open block                                | yes                                                   | embeddings                                               | Exposes retrieval modes to end users                                                                                          |
| `/graph`                       | #8             | yes                                           | Stats chips, entity list, ego-network SVG, insights, merge candidates                                                   | Search, open entity, confirm/reject edge, merge   | partly                                                | graph worker                                             | Monospace "extractor heuristic-v1" badges. Search input collapses to about 45 px ("S"), see `j-graph.png`                     |
| `/brief`                       | #9             | yes                                           | **No**                                                                                                                  | none                                              | "not built yet"                                       | –                                                        | **FeatureScaffold "Planned for M7"**                                                                                          |
| `/responsible-ai`              | #10 (owners)   | yes                                           | Security events, retention, model registry with SHA-256, eval reports with git SHA                                      | Filter events                                     | no; aimed at developers                               | owner role                                               | Developer dashboard                                                                                                           |
| `/evaluation`                  | **not in nav** | 404 → "Not available" unless allow-listed     | Metric tables (Recall@k, MRR, CIs, git SHA, hardware)                                                                   | –                                                 | –                                                     | `EVAL_DASHBOARD_ENABLED` + user allow-list               | Developer tool                                                                                                                |
| `/settings`                    | #11            | yes                                           | Theme, links, API health                                                                                                | Theme                                             | –                                                     | –                                                        | **"Appearance works now. Everything else is planned." "Planned for M2/M4/M5"**, which is stale: members and integrations work |
| `/settings/members`            | via /settings  | yes                                           | Members, invite link                                                                                                    | Invite (link only, no e-mail)                     | yes                                                   | –                                                        | –                                                                                                                             |
| `/settings/integrations`       | via /settings  | yes                                           | MCP token create/revoke, external MCP servers                                                                           | Create token, add server                          | yes                                                   | `MCP_ENCRYPTION_KEYS` for authenticated external servers | Technical but appropriate                                                                                                     |
| `/invite`                      | public         | yes                                           | Accept invitation                                                                                                       | yes                                               | yes                                                   | –                                                        | –                                                                                                                             |

- **Command palette (⌘K):** it only offers "Go to …" for nav items and theme switching (`cmdk` step in `journeys.json`). The top-bar button reads "Search or jump to…", but it does not search content and has no "New page" or "Ask" actions.
- **Route-level error and loading boundaries:** none (`apps/web/src/app` has no `error.tsx` or `loading.tsx`). `/responsible-ai` and `/evaluation` spin forever if bootstrap fails (`responsible-ai-view.tsx:554-560`, `evaluation-view.tsx:156-168`).
- **Workspace creation:** there is no UI to create or rename a workspace. Bootstrap silently creates "{name}'s workspace" (`apps/api/src/devasya_api/services/workspaces.py:117-135`).

---

## 4. M1–M8 feature reality matrix

Classifications as defined in the brief. "Verified" means I exercised it in the browser during this audit unless another source is named.

### M1: Foundation

| Feature                        | Status                                | Evidence                                                                                                                                                                                                                                                                                                                                                           |
| ------------------------------ | ------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Authentication / session       | **UNVERIFIED (live)**, WORKING (mock) | PKCE callback, `getClaims()` in proxy and layout, sign-in to `/inbox` in 1.1 s with mock auth. Live Google OAuth has never been tested (docs-claims.md). The dev DB has **no** user with a non-test e-mail domain (23,142 `example.test` users and 1,238 with no e-mail; read-only SQL), so the real Supabase project has not completed a sign-in against this DB. |
| Workspace creation / isolation | PARTIAL                               | Auto personal workspace on bootstrap works. Isolation is covered by RLS and `make db-audit` (10 passed, earlier run). No create, rename or switch-to-new-workspace UI; `POST /workspaces` is BACKEND ONLY.                                                                                                                                                         |
| Navigation / shell             | PARTIAL                               | 11 nav items. 2 are scaffolds and the landing page is a placeholder. Sidebar page tree works.                                                                                                                                                                                                                                                                      |
| Database and storage           | PARTIAL                               | Postgres with RLS works. **No file or object storage exists at all.**                                                                                                                                                                                                                                                                                              |
| Collaboration / permissions    | WORKING                               | Yjs/Hocuspocus editing saved ("All changes saved"). Members and invite links render. Two-user collab, offline merge and revocation are covered by e2e (`collaboration.spec.ts`, `sharing.spec.ts`; 70 passed in the last `make e2e`). No page-level sharing.                                                                                                       |
| Health / infra                 | WORKING                               | `/api/v1/health` 200. API cold start is about 13 s (model warm-up, plus Hugging Face Hub HEAD requests at every start, see `api.log`).                                                                                                                                                                                                                             |

### M2: Core workspace and knowledge

| Feature                 | Status                                                 | Evidence                                                                                                                                                                                                           |
| ----------------------- | ------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Inbox and capture       | **UI ONLY (placeholder)**                              | No API calls, all buttons disabled. No backend (backend.md §13).                                                                                                                                                   |
| Pages and editor        | WORKING                                                | J5: page created (`POST /pages` 201, 88 ms), 4 blocks typed, synced, projected and searchable within 5.3 s.                                                                                                        |
| Structured databases    | **UI ONLY (scaffold)**                                 | No tables, no API.                                                                                                                                                                                                 |
| Search                  | WORKING                                                | J6a: hybrid search found the exact block, `POST /search` 174 ms warm, **3.1 s on the first request after API start**.                                                                                              |
| Ask interface           | WORKING (plumbing, mock LLM); live quality PARTIAL     | J6: streamed answer, 2.6 s first answer (1.9 s server, cold), 129 ms warm. Live Groq through the eval CLI: Phase 1 5/5 correct; batch 1 11 answered, P/R 0.818, 2 false abstentions; per-answer latency 80–865 ms. |
| Citations / grounding   | WORKING                                                | Citation chip S1 links to the source block; "Confidence: Medium" shown.                                                                                                                                            |
| Abstention              | WORKING (mock)                                         | "What is the office wifi password?" returned "Not enough information in this workspace to answer. Nothing below is cited." Live: 57% of unanswerable questions abstained (docs-claims.md, M3).                     |
| Changesets and approval | WORKING (with collab secret) / **BROKEN in your .env** | J10: diff, approve, applied in under 1 s, block present on the page, Undo button shown. Without `COLLAB_INTERNAL_SECRET`, tools fail (J8b).                                                                        |
| Daily brief             | **UI ONLY (scaffold)**                                 | No backend.                                                                                                                                                                                                        |
| Living pages            | INACCESSIBLE / PARTIAL                                 | Only as the manual "Maintenance" workflow on `/delegate`, which needs a page id. Nothing runs automatically. Scripted LLM only.                                                                                    |

### M3: RAG and retrieval quality

| Feature                   | Status                        | Evidence                                                                                                                 |
| ------------------------- | ----------------------------- | ------------------------------------------------------------------------------------------------------------------------ |
| Ingestion / indexing      | WORKING                       | Collab projection → outbox → embeddings, about 5 s edit-to-searchable (J5→J6a). Only typed page content can be ingested. |
| Chunking / embeddings     | WORKING                       | Block-level bge-small embeddings (`page indexed` in `worker.log`).                                                       |
| Hybrid retrieval          | WORKING                       | RRF of lexical and vector. On the synthetic set, hybrid does not beat semantic (M3.md:196).                              |
| Reranking                 | WORKING                       | Local MiniLM cross-encoder warmed at API start.                                                                          |
| Citation validation       | WORKING                       | Covered by unit and integration suites; observed one valid citation in J6.                                               |
| Abstention                | WORKING / quality PARTIAL     | See M2.                                                                                                                  |
| Evaluation infrastructure | BACKEND ONLY / developer tool | `/evaluation` is not in nav and is 404 unless allow-listed. Synthetic dataset of 147 queries, below the spec's 150.      |

### M4: Agents and MCP

| Feature                    | Status                                      | Evidence                                                                                                                                                                                                                                                                                                               |
| -------------------------- | ------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Agent runtime              | WORKING (scripted) / quality **UNVERIFIED** | J8: a natural task with the mock LLM gives a 1-step plan, no tools, "I found no supporting workspace evidence". With directives: a real tool call, changeset, approval, apply. No live-LLM agent run has ever been evaluated in-app.                                                                                   |
| Tools / permissions        | WORKING                                     | Tool table shows permission per tool. Write tools only propose.                                                                                                                                                                                                                                                        |
| Durable execution          | WORKING, with **critical bugs**             | Checkpoint resume works. Late approval fails the run (Bug C2). The sweeper crosses environments (Bug C1).                                                                                                                                                                                                              |
| Progress / cancellation    | WORKING                                     | SSE event log rendered. The first events response took 1.06–1.36 s. Cancel is covered by e2e.                                                                                                                                                                                                                          |
| Run status truthfulness    | **BROKEN**                                  | J8b: three failed `append_to_page` calls, "Step 1 failed", yet the status is **Completed** (Bug C3).                                                                                                                                                                                                                   |
| MCP server                 | WORKING                                     | Token created in the UI. `initialize` 200, `tools/list` returns 10 tools (get_citations, get_page, get_page_blocks, graph_neighbors, graph_search, inspect_changeset, list_pages, search_conversations, search_workspace, summarize_material). `search_workspace` returned the Atlas block. Tokens revoked afterwards. |
| MCP client                 | PARTIAL                                     | UI works and the SSRF guard rejected `https://mcp.example.com/mcp` ("That address is not allowed. Use a public https URL."). It works against a local SDK server in e2e. `MCP_ENCRYPTION_KEYS` is unset in your .env, so authenticated connections cannot be stored (`mcp/crypto.py:53-58`).                           |
| External MCP compatibility | **UNVERIFIED**                              | Never tested with Claude Desktop, Cursor or ChatGPT (M4_M5_FINAL_REPORT.md:189). The MCP URL is `http://127.0.0.1:8000/mcp`, which remote clients cannot reach.                                                                                                                                                        |

### M5: Voice

| Feature                           | Status                  | Evidence                                                                                                                                             |
| --------------------------------- | ----------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------- |
| Audio capture                     | WORKING (synthetic mic) | Chromium fake device fed a `say`-generated WAV. AudioWorklet and WebSocket session started; listening at 553 ms.                                     |
| Speech recognition                | WORKING (synthetic)     | Transcript "Why did we choose **Superbase**?", 4.2 s after start (the audio is about 2.6 s plus endpointing). Retrieval still found the right block. |
| Speech generation                 | WORKING (synthetic)     | "Speaking…" state; Kokoro local.                                                                                                                     |
| Streaming                         | WORKING                 | Answer text 5.4 s after session start.                                                                                                               |
| Barge-in                          | UNVERIFIED here         | Covered by e2e with synthetic audio (`talk.spec.ts`, `barge-in.wav`).                                                                                |
| Frontend accessibility            | **BROKEN in your .env** | "Voice is not available. Missing: asr: VOICE_ASR_PROVIDER is disabled …" (`r-talk` step).                                                            |
| Physical microphone / human voice | **UNVERIFIED**          | Never tested (M5.md:12-14).                                                                                                                          |

### M6: Multi-agent

| Feature                              | Status                     | Evidence                                                                                                                                             |
| ------------------------------------ | -------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------- |
| Supervisor / specialists / workflows | MOCKED (scripted LLM only) | All M6 metrics come from scripted providers (M6.md:73, "perfect scores reflect scripted model outputs"). In-app they are exposed as 5 radio buttons. |
| Parallel execution                   | BACKEND ONLY in effect     | `MULTI_AGENT_MAX_PARALLEL=3`. Users cannot see that anything runs in parallel, apart from the execution trace.                                       |
| Verification                         | PARTIAL                    | A lexical claim check in the multi-agent verify node only, not in Ask (backend.md §9). NLI is off.                                                   |
| Model integrations                   | PARTIAL                    | Groq configured. The agent path has never been run live.                                                                                             |
| User-facing delegation               | PARTIAL                    | The run and changeset UI is good. Choosing a workflow is a developer decision pushed onto the user.                                                  |

### M7: Knowledge graph

| Feature                      | Status                      | Evidence                                                                                                                                                                                                                                                                                                                      |
| ---------------------------- | --------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Entity / relation extraction | WORKING but **low quality** | From 4 sentences, `heuristic-v1` produced Atlas (Project), Project Atlas (Page), **"Chase Stripe" (Person, wrong: "Chase" is a verb)**, Northwind Labs (Org), and the task. It **missed "Priya Sharma"** (the named lead), **the Supabase decision** and **the March 14 launch** (`j-graph.png`, `journeys.json` graph step). |
| Provenance                   | WORKING                     | The entity panel shows the evidence sentence, method, model version and confidence (`x-graph-entity.png`).                                                                                                                                                                                                                    |
| Entity resolution            | BACKEND ONLY / unmeasured   | Merge candidates tab exists. No precision/recall reported (docs-claims.md).                                                                                                                                                                                                                                                   |
| Graph updates                | WORKING                     | "graph page updated" in `worker.log` after the edit.                                                                                                                                                                                                                                                                          |
| GraphRAG in Ask              | PARTIAL                     | On by default, plus a user-facing toggle. Answer-quality impact not measured live. Recall up, MRR down on synthetic data.                                                                                                                                                                                                     |
| Graph explorer               | PARTIAL                     | List plus ego network. Search input layout bug. No whole-graph view.                                                                                                                                                                                                                                                          |
| Graph analytics              | BACKEND ONLY in effect      | Insights tab (PageRank, Louvain, gaps). Meaningless on a 1-page workspace.                                                                                                                                                                                                                                                    |
| Usefulness to users          | Low today                   | Extraction errors are visible on the first page a user writes.                                                                                                                                                                                                                                                                |

### M8: Responsible AI

| Feature                    | Status                    | Evidence                                                                  |
| -------------------------- | ------------------------- | ------------------------------------------------------------------------- |
| Prompt-injection screening | WORKING (regex)           | On by default with redaction. Unit and integration tested.                |
| Claim verification         | PARTIAL                   | Lexical only, multi-agent only.                                           |
| Security event logging     | WORKING                   | Table and dashboard. "No security events recorded" for the new user.      |
| Retention / deletion       | WORKING (cron)            | Daily `run_retention`. No user-initiated deletion or export UI.           |
| Model / dataset lineage    | PARTIAL                   | Model registry with checksums. No lineage code (backend.md §9).           |
| Fairness evaluation        | Offline only              | ML reports; visible as a table to owners.                                 |
| RAI dashboard              | WORKING, developer-facing | SHA-256s, git SHAs, run ids. It answers no question a workspace user has. |

---

## 5. End-to-end user journey results

All journeys ran on the production build with mock auth and the mock LLM unless stated (`journeys.json`, `talk.mjs`, `realcfg.mjs`, `mcp.mjs`, `late-approve.mjs`).

| #     | Journey                           | Steps                                                             | Expected                                          | Actual                                                                                                                                                                     | API calls                                                      | DB effect                                                | Usable?                                                                  |
| ----- | --------------------------------- | ----------------------------------------------------------------- | ------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------- | -------------------------------------------------------- | ------------------------------------------------------------------------ |
| J1    | First open                        | `/` → sign-in → Google                                            | Understand the product and see the primary action | Sign-in shows only the tagline. After sign-in the user lands on the Inbox placeholder with disabled buttons                                                                | `POST /me/bootstrap` 200 (12–491 ms), `GET /pages/tree`        | personal workspace created                               | **No**: the first screen is a dead end                                   |
| J2    | Create / enter workspace          | automatic                                                         | Create or choose a workspace                      | Auto-created "Dave Tester's workspace". No create or rename UI                                                                                                             | bootstrap                                                      | `workspaces`, `memberships` rows                         | Partly                                                                   |
| J3    | Capture a text note               | Inbox → Text                                                      | Note captured and filed                           | **Button disabled, "Coming in M4"**                                                                                                                                        | none                                                           | none                                                     | **No**                                                                   |
| J4    | Upload a file                     | any screen                                                        | Upload and index                                  | **No file input on any route** (`input[type=file]` count 0 on /inbox, /pages, /ask, /delegate, /databases) and no backend                                                  | none                                                           | none                                                     | **No**                                                                   |
| J5    | Create and edit a page            | Pages → Create → title → type 4 lines                             | Saved, collaborative                              | Saved, "All changes saved", in the tree                                                                                                                                    | `POST /pages` 201 88 ms, `PATCH` 44 ms, collab WS              | `pages`, `page_documents`, `blocks`, embeddings, kg rows | **Yes**                                                                  |
| J6a   | Search                            | Search "Supabase row level security"                              | Exact block found                                 | Found in 5.3 s after typing (indexing included)                                                                                                                            | `POST /search` 174 ms warm / 3,129 ms cold                     | –                                                        | Yes                                                                      |
| J6/J7 | Ask with citations                | Ask "Why did we choose Supabase?"                                 | Grounded answer, citations                        | Answer with S1 citation linking to the block, "Confidence: Medium". Unanswerable question abstained                                                                        | `POST /ask` (SSE) 1,892 ms cold, 129 ms warm                   | `conversations`, `messages`, `message_citations`         | **Yes** (plumbing). Live quality: see M2                                 |
| J8a   | Delegate (natural language)       | "Turn the Atlas risks into a task list on the Project Atlas page" | Plan, read page, propose tasks                    | Mock LLM: 1-step plan, no tools, "I found no supporting workspace evidence. I did not change anything." **Live LLM not tested**, so whether this works for real is unknown | `POST /agent/runs` 202, SSE events                             | `agent_runs`, events                                     | **Unverified**                                                           |
| J8b   | Delegate with your real .env gaps | same, with a scripted append                                      | Proposed change                                   | `append_to_page failed (document_service_unavailable)` ×3, "Step 1 failed", **status Completed**                                                                           | as above                                                       | run marked completed                                     | **No** (in your config)                                                  |
| J9    | Observe progress                  | run page                                                          | Live progress                                     | Live event log, plan, tool table, result                                                                                                                                   | SSE `GET …/events` (1.06–1.36 s first response)                | –                                                        | Yes                                                                      |
| J10   | Review and approve a changeset    | Review link → Approve                                             | Diff, apply, undo                                 | Diff "1 added", Approve → Applied, history, Undo, "Open updated page". Block appears in the editor                                                                         | `GET /changesets/{id}`, `POST …/approve` 79 ms                 | `changesets`, `changeset_events`, collab apply           | **Yes** (with collab secret)                                             |
| J10b  | Approve after 5 min               | wait 330 s, approve                                               | Applied, run completes                            | **Changeset Applied, run "Failed (limit_timeout)"** (run `d76d6a71…`, `late-approve.log`)                                                                                  | same                                                           | inconsistent run state                                   | **Broken**                                                               |
| J11   | Explore the graph                 | Graph                                                             | People, projects, decisions                       | 5 entities, 1 wrong, 3 key facts missed. Entity panel with evidence works                                                                                                  | `GET /graph/nodes` 32 ms, `/graph/stats` 41 ms                 | kg rows                                                  | Partly                                                                   |
| J12   | Voice Ask                         | Talk → Start (synthetic mic)                                      | Spoken cited answer                               | Transcript at 4.2 s, cited answer at 5.4 s, TTS speaking                                                                                                                   | `GET /voice/config` 771 ms (first), `POST /voice/sessions`, WS | `voice_sessions`                                         | Yes with local providers. **No in your .env** ("Voice is not available") |
| J13   | MCP                               | Settings → Integrations → token → external client                 | Connect a client                                  | Token modal (shown once), MCP `initialize` / `tools/list` / `tools/call` 200. External server: SSRF rejection message                                                      | `POST /mcp/tokens`, `/mcp`                                     | `mcp_access_tokens` (revoked after)                      | Yes, for a local client. Remote clients UNVERIFIED                       |

---

## 6. Frontend-to-backend integration gaps

| Gap                         | Frontend                                                                       | Backend                                                                                     |
| --------------------------- | ------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------- |
| Capture and upload          | Inbox buttons disabled (`features/inbox/capture-channels.ts:19-40`)            | nothing                                                                                     |
| Databases                   | `app/(app)/databases/page.tsx` scaffold                                        | nothing                                                                                     |
| Daily brief                 | `app/(app)/brief/page.tsx` scaffold                                            | nothing                                                                                     |
| Living pages                | Hidden as the "Maintenance" workflow radio                                     | manual `workflow=maintenance` only (`agents/multi/workflows.py:48-60`)                      |
| Pending-approvals inbox     | `listChangesets` unused (`use-changesets.ts:33-43`)                            | `GET /changesets` exists                                                                    |
| Workspace create / rename   | none                                                                           | `POST /workspaces`, `GET /workspaces/{id}`                                                  |
| Graph rebuild and query     | none                                                                           | `POST /graph/rebuild`, `POST /graph/query`                                                  |
| Content search in ⌘K        | palette navigates only                                                         | `POST /search` exists                                                                       |
| Run status vs tool failures | UI trusts `status`                                                             | runtime sets `completed` after failed steps                                                 |
| Approval after deadline     | UI offers Approve indefinitely                                                 | deadline fixed at `created_at + 300 s` (`agents/service.py:247`, `store.py:99-101`)         |
| Talk WS host check          | `transport.ts:63-73` requires `ws_url` host == `NEXT_PUBLIC_API_BASE_URL` host | `localhost` vs `127.0.0.1` mismatches fail silently as "connection failed" (static reading) |

---

## 7. Coming Soon and placeholder inventory (user-visible)

| Location                                                           | Text                                                                                                                                                                                        |
| ------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `features/inbox/inbox-view.tsx:26-49`, `capture-channels.ts:19-40` | "Planned for M4". "Coming in M4" ×3, "Coming in M5". "Capture actions are disabled until they are built. Voice capture follows text, documents and web." "How the inbox will work"          |
| `app/(app)/databases/page.tsx:10-22`                               | "Planned for M2". "Databases are not built yet."                                                                                                                                            |
| `app/(app)/brief/page.tsx:10-22`                                   | "Planned for M7". "Briefs are not built yet."                                                                                                                                               |
| `features/settings/settings-view.tsx:12-14,42,72-83`               | "Appearance works now. Everything else is planned." "Account and sign-in: Planned for M2", "AI model and data controls: Planned for M4", "Voice and microphone preferences: Planned for M5" |
| `features/evaluation/evaluation-view.tsx:190,196`                  | "Run the evaluation harness to publish a report."                                                                                                                                           |
| `features/responsible-ai/responsible-ai-view.tsx:477,497-501`      | "Run the evaluation targets to publish them."; "Known limitations" is a hard-coded list                                                                                                     |
| `features/talk/talk-workspace.tsx:69-73`                           | "(test double)" when fake providers are configured                                                                                                                                          |
| `app/manifest.ts:4-5`                                              | the service worker is "planned" (comment); `start_url: /inbox`                                                                                                                              |

Internal milestone numbers (M2, M4, M5, M7) shown to end users are the clearest signal that the product is a milestone log rather than an application.

---

## 8. Mocked versus real functionality

| Capability                          | Real in this repo                                        | Only scripted / mocked so far                                                                         |
| ----------------------------------- | -------------------------------------------------------- | ----------------------------------------------------------------------------------------------------- |
| Editor, collab, offline, projection | real                                                     | –                                                                                                     |
| Embeddings, reranker, hybrid search | real local models                                        | evaluation data is synthetic (Lumora)                                                                 |
| Ask generation                      | real Groq path, live-sampled on 16 questions via the CLI | in-app UI tests and e2e use the mock LLM                                                              |
| Agent (delegate)                    | runtime, tools, changesets real                          | **every quality number** (26/26 tasks) comes from a scripted LLM and fake tools                       |
| Multi-agent workflows               | graph real                                               | **all** results scripted (M6.md:73)                                                                   |
| Graph extraction                    | heuristic real                                           | LLM extractor tested with a scripted LLM only                                                         |
| Voice                               | faster-whisper, Kokoro and Silero real                   | synthetic `say` audio only. No physical mic, no Hinglish. Time to first spoken reply excludes the LLM |
| Auth                                | Supabase JWKS verification code real                     | live Google OAuth never run                                                                           |
| Classifier, fine-tuned embedder     | artifacts exist                                          | **off by default**, not used in the product path                                                      |
| Fairness                            | offline reports                                          | not connected to any product behaviour                                                                |
| Deployment, CI                      | Dockerfiles exist                                        | never deployed; GitHub CI never executed                                                              |

There are no production-reachable fakes: `fake` voice and `hash` embeddings are rejected outside development and test (`core/config.py:391-392`).

---

## 9. Performance findings with measurements

Method: Playwright with Chromium, cold context per route, cache disabled through CDP, bytes from `Network.loadingFinished`, `perf-prod.json` and `perf-dev.json`. Client navigation means clicking sidebar links in one session. API timings come from structured `duration_ms` logs (`api.log`). Everything ran on localhost on one Mac, so network latency to Supabase or Groq is **not** included.

### Measurements

| Metric                                | Production build                 | Dev server (`next dev`, warm compile cache)                                    |
| ------------------------------------- | -------------------------------- | ------------------------------------------------------------------------------ |
| TTFB per route                        | 7–9 ms                           | 70–884 ms (first hit compiles; `/pages/[id]` 884 ms, `/responsible-ai` 743 ms) |
| First contentful paint                | 32–72 ms                         | 124–944 ms                                                                     |
| JS transferred per route              | 447–471 KB (editor route 807 KB) | 1,988–2,843 KB                                                                 |
| Requests per cold load                | 51–66                            | 42–71                                                                          |
| Client-side nav (sidebar click to h1) | 31–68 ms                         | 30–111 ms                                                                      |
| Page editor ready (contenteditable)   | 707 ms                           | 1,743 ms                                                                       |

| Backend event                                         | Time                                                     |
| ----------------------------------------------------- | -------------------------------------------------------- |
| API process start to ready (model warm-up)            | ≈13.3 s (`api.log` 19:55:01.9 → 19:55:15.2)              |
| First `POST /search` after start                      | 3,129 ms (then 172 ms)                                   |
| First `POST /ask` after start                         | 1,892 ms (then 129 ms; mock LLM ≈ 0 ms)                  |
| `GET /voice/config` first call                        | 771 ms                                                   |
| `GET /responsible-ai/overview`                        | 548 ms                                                   |
| `GET /agent/runs/{id}/events` first response          | 1,060–1,355 ms                                           |
| `POST /me/bootstrap`                                  | 12–100 ms typical, 491 ms worst                          |
| Live Groq answer latency (eval CLI, 16 calls)         | 80–865 ms, p50 348 ms (`~/devasya-m6m8/live/phase1.log`) |
| Edit to searchable (collab debounce → outbox → embed) | ≈5.3 s                                                   |
| Voice: start → listening / transcript / answer text   | 0.55 s / 4.2 s / 5.4 s (2.6 s audio clip)                |

### Bottlenecks

| #   | Bottleneck                                                                                                                                                                                                                           | Evidence                                       | User impact                                                                                                                                                         | Likely fix                                                                                                                   |
| --- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ---------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------- |
| P1  | **Dev server** compiles on first hit and ships unminified JS, 4.4× the production bytes                                                                                                                                              | table above                                    | Every first click in dev takes 0.5–1 s; this is probably most of what "feels slow"                                                                                  | Use `pnpm build && pnpm start` for product reviews and demos. Keep `next dev` for coding                                     |
| P2  | **API cold start** loads embedder and reranker and makes Hugging Face Hub HEAD requests on every start (`api.log`: "HTTP Request: HEAD https://huggingface.co/…")                                                                    | 13 s start, first search 3.1 s                 | After each restart the UI looks broken or slow, and startup fails or stalls without network                                                                         | Set `HF_HUB_OFFLINE=1` once models are cached, pin local model paths, and make the first-query warm-up cover the search path |
| P3  | **Editor bundle**: one chunk of 1.18 MB raw / 356 KB gzip (Mantine + ProseMirror + emoji + BlockNote, `.next/static/chunks/0-3px6484q146.js`), loaded through two chained dynamic imports (`page-view.tsx:25` → `page-editor.tsx:9`) | editor route 807 KB vs 450 KB, ready at 707 ms | Opening a page is the slowest common action                                                                                                                         | Collapse the two dynamic imports into one, preload on hover of tree items, drop the emoji picker data from the initial chunk |
| P4  | Run events SSE first response ≈1.1–1.4 s                                                                                                                                                                                             | `api.log`                                      | The run page looks idle for about a second                                                                                                                          | Send already-persisted events immediately, before the long poll waits                                                        |
| P5  | Bootstrap gate before every workspace query (`workspace-provider.tsx:42-46`)                                                                                                                                                         | every route waits for `POST /me/bootstrap`     | +1 RTT on every full load; with remote Supabase/API this compounds                                                                                                  | Return the workspace in the server layout, or cache it, and use GET instead of a POST on every load                          |
| P6  | Per-full-request `getClaims()` twice (proxy + layout)                                                                                                                                                                                | `proxy.ts`, `app/(app)/layout.tsx:17`          | Not measured with real Supabase. JWKS is cached globally (`auth-js GoTrueClient.js:42-69`), so the cost is only high if the project still uses HS256 legacy secrets | Verify the project's JWT signing keys are asymmetric                                                                         |

**Not the problem:** React rendering, client navigation and API latency for normal CRUD (8–90 ms). Ask with Groq is fast (p50 348 ms per answer in the CLI). The perceived slowness should not be fixed with random caching.

---

## 10. UI/UX findings

**What is good.** Typography (Inter), spacing and the neutral palette are consistent and calm. Empty states exist on most screens. The changeset review screen (`j-changeset-applied.png`) and the Ask thread with source cards (`j-ask-answer.png`) look like a professional SaaS product. Accessibility is strong: axe WCAG 2 A/AA found **no violations** on /inbox, /ask, /delegate, /talk, /graph and /settings/integrations. The 390 px mobile layout has no horizontal overflow.

**What makes it feel like a prototype:**

1. **Milestone labels shown to users** on the landing page, Databases, Brief and Settings.
2. **11 flat nav items** with equal weight. Capture, Ask, Delegate and Talk are four entry points into one assistant. Search, Graph, Brief and Responsible AI are peers of Pages. Nothing ranks what matters.
3. **Developer artefacts in the product:**
   - "API reachable" in the sidebar at all times.
   - Monospace `heuristic-v1` badges and confidence percentages in the graph.
   - "rank · score 0.842" on Ask sources.
   - Raw JSON output in the multi-agent trace.
   - SHA-256 and git SHA in Responsible AI.
   - 55 raw Kokoro voice ids (`af_alloy`, `zm_yunyang` …) with no human names or language grouping.
   - Exposed Hybrid/Keyword/Semantic search modes.
   - A "Use knowledge graph (workspace default)" checkbox in Ask.
4. **The Delegate workflow picker** asks users to choose between Delegate, Research, Plan & execute, Maintenance and Complex. These are implementation strategies. The product should route the task itself; that was the point of the supervisor.
5. **Empty workspace leads to dead AI.** Ask, Search, Graph, Delegate and Talk all return nothing on a new workspace, and none of them links to "create a page first" or offers sample content.
6. **Layout bugs:**
   - The graph search input collapses to about 45 px at 1440 px (`j-graph.png`).
   - Axe found on the editor page: critical `label` (1) and serious `aria-input-field-name` (1).
   - Axe found on Responsible AI: serious `scrollable-region-focusable`.
   - Console error on the journey: CSP blocks an inline style ("Applying inline style violates … style-src-elem 'self' 'nonce-…'"), probably from Mantine or BlockNote.
7. **Error handling:** there are no route error boundaries, so any render error replaces the whole app with the global error page. Two pages spin forever on bootstrap failure.

Screenshots: `~/devasya-audit/screens/`. The key ones are `fresh-01-after-signin.png` (landing), `fresh-*_databases.png`, `fresh-*_brief.png`, `j-ask-answer.png`, `j-changeset-applied.png`, `j-graph.png`, `x-graph-entity.png`, `x-rai.png`, `j-talk.png`, and `m_*.png` (mobile).

---

## 11. Security and reliability blockers

| #   | Issue                                                                                                                                                                                                                                  | Evidence                                                                                                                                                                                       | Risk                                                                                                                        |
| --- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------- |
| S1  | **The agent sweeper is global across queues and environments.** `_SWEEP` selects every claimable run in `agent_runs` regardless of `AGENT_QUEUE_NAME` (`agents/store.py:211-219`). The e2e suite and dev share the `devasya` database. | Runs owned by `example.test` users (`24e06e2b…`, `9346dfa2…`) were executed against Groq when you started `make dev-agent` on 22 Dec. My audit worker then completed `cef7a067…` the same way. | Spends provider quota on test data. Could apply test changesets in the wrong environment. There is no switch to disable it. |
| S2  | **The dev DB is shared with tests**: 23,932 workspaces, 23,142 `example.test` users                                                                                                                                                    | read-only SQL                                                                                                                                                                                  | Nothing in dev reflects a real user. Every sweeper, retention or graph cron runs over test junk                             |
| S3  | `summarize_material` is exposed to MCP **read** tokens and calls the LLM (`tools/workspace.py:698-710`)                                                                                                                                | backend.md §5–6                                                                                                                                                                                | An external client with a read token can spend your LLM quota, bounded only by `MCP_RATE_LIMIT_PER_MINUTE=60`               |
| S4  | Missing `COLLAB_INTERNAL_SECRET` and `MCP_ENCRYPTION_KEYS` degrade features silently, without a startup error                                                                                                                          | J8b                                                                                                                                                                                            | Features look broken with no admin-facing explanation                                                                       |
| S5  | Hugging Face Hub network calls at every worker or API start                                                                                                                                                                            | `api.log`, `phase1.log`                                                                                                                                                                        | Startup depends on the internet; it is a supply-chain and availability risk                                                 |
| S6  | Collab runs with auth `disabled` when `SUPABASE_URL` is unset (`apps/collab/src/config.ts:137`)                                                                                                                                        | static                                                                                                                                                                                         | Dev-only (production refuses it), but easy to run by mistake                                                                |
| S7  | Never deployed. CI never executed. Live OAuth never run. Sentry delivery untested                                                                                                                                                      | docs-claims.md                                                                                                                                                                                 | Every "production ready" statement is unproven                                                                              |

---

## 12. Critical bugs (reproduced)

| ID  | Bug                                                                                                                   | Repro                                                                  | Evidence                                                                                                               |
| --- | --------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------- |
| C1  | Sweeper resumes runs from other environments or queues (S1)                                                           | Start `make dev-agent` with any leftover e2e runs in the DB            | DB rows above; 16 Groq requests (about 12.4k tokens) on 22 Dec                                                         |
| C2  | **Approving after 300 s from run creation applies the change but fails the run** with `limit_timeout`                 | Delegate → wait for "Waiting for your approval" → wait 330 s → Approve | run `d76d6a71…`: changeset "Applied", run "The run failed (limit_timeout)" (`late-approve.log`, `x-late-approval.png`) |
| C3  | **A run whose only step failed is shown as "Completed"**, with the summary "I found no supporting workspace evidence" | Run without `COLLAB_INTERNAL_SECRET`, or any tool failure              | `realcfg` step: three `append_to_page failed (document_service_unavailable)`, then "Status: Completed"                 |
| C4  | Delegate cannot read or modify pages in the real local config                                                         | `make dev-api`/`dev-agent` with the current `apps/api/.env`            | `document_service_unavailable`; `documents/client.py:101-107` requires a secret of 32 or more characters               |
| C5  | Talk unavailable in the real local config                                                                             | same                                                                   | "Missing: asr: VOICE_ASR_PROVIDER is disabled"                                                                         |
| C6  | Graph extractor misclassifies verbs as people and misses obvious people, decisions and dates                          | 4-sentence page                                                        | "Chase Stripe" as Person; Priya Sharma, the Supabase decision and March 14 missing                                     |
| C7  | Graph search input collapsed                                                                                          | /graph at 1440 px                                                      | `j-graph.png`                                                                                                          |
| C8  | Landing page and Settings show stale "not built" text for features that ship                                          | /inbox, /settings                                                      | §7                                                                                                                     |
| C9  | `/responsible-ai` and `/evaluation` spin forever if bootstrap fails                                                   | static                                                                 | `responsible-ai-view.tsx:554-560`, `evaluation-view.tsx:156-168`                                                       |

---

## 13. Features to hide or consolidate

| Feature                                                                                     | Recommendation                                                                                   | Reason                                                             |
| ------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------ |
| Databases, Daily Brief                                                                      | **Hide from nav** until built                                                                    | Placeholders with milestone numbers                                |
| Inbox (as landing page)                                                                     | Hide until capture exists, or build minimal text and file capture now (P1)                       | The landing page is a dead end                                     |
| Responsible AI, Evaluation                                                                  | Move under Settings → "Admin / Diagnostics", owner-only                                          | Developer dashboards; no workspace user question is answered there |
| Search page                                                                                 | Merge into ⌘K (content search) and Ask                                                           | Three search-like entry points                                     |
| Delegate workflow picker                                                                    | Remove; let the supervisor choose. Keep "Maintenance" only as a page action ("Update this page") | Implementation detail pushed onto the user                         |
| Talk                                                                                        | Make it a mode of the Ask/Delegate composer (mic button), not a separate destination             | Same assistant, different input                                    |
| Graph                                                                                       | Keep as a secondary "Explore" view, and surface entities inline on pages ("People mentioned")    | Low value standalone with heuristic extraction                     |
| Search modes, the graph toggle, provider names, rank/score, version badges, "API reachable" | Hide behind a debug flag                                                                         | Developer artefacts                                                |

---

## 14. Product coherence assessment

1. **What does Devasya do today?** You write pages in a good collaborative editor. You can ask questions about what you wrote and get cited answers. You can ask an agent to propose edits, which you review as a diff and approve or undo. Developers can connect an MCP client to read the workspace.
2. **First five minutes:** sign in, land on a disabled Inbox, find Pages, create a page, type, go to Ask and get a cited answer about the text you typed 30 seconds earlier. That is the whole loop. Nothing is pre-filled, there is nothing to import, and capture is not possible.
3. **Primary daily workflow:** none is designed. The spec's loop (capture → auto-organize → brief → ask → delegate) has its first three steps missing.
4. **How Inbox, Pages, Ask, Agents, Voice and Graph relate:**
   - Pages are the only source of data.
   - Ask, Agents, Voice and Graph all read pages.
   - Agents and Voice-Delegate write pages through changesets.
   - The Inbox is connected to nothing.
   - Voice is a different input to Ask and Delegate, presented as a separate product.
   - The Graph is a side effect of page edits, shown on its own page.
5. **One journey or eight milestones?** Eight milestones. The nav order mirrors the build order, and internal milestone numbers are user-visible.
6. **Valuable to users:** the editor, Ask with citations and abstention, changeset review with undo, and the MCP server (for technical users).
7. **Technically impressive, little user value today:**
   - multi-agent supervisor with 5 workflows (scripted-only)
   - graph analytics (PageRank, communities)
   - Responsible AI dashboard
   - evaluation dashboard
   - model registry
   - fairness reports
   - fine-tuned embedder and classifier (switched off)
   - 55-voice TTS picker
8. **Hide until ready:** Databases, Brief, Inbox (unless minimal capture ships), Evaluation, Responsible AI (move to admin), and the workflow picker.
9. **Default landing screen:** a **Home** that combines a single composer (type, ask, delegate, mic, attach), recent pages, and "Needs your review" (pending changesets, using the unused `GET /changesets`). An empty workspace shows a one-click sample workspace and an "Import Markdown" action.
10. **Smallest coherent version (the "usable core"):** Pages + Quick capture (text and file to a page) + Ask (cited, abstaining) + Delegate with review and undo, inside one composer, plus a pending-approval list and ⌘K content search. All of it should run from one documented, working local config. Everything else is secondary.

---

## 15. Recommended product architecture and navigation

```
Sidebar
  Home            ← composer (Ask / Delegate / Capture auto-detected, mic, attach), Needs review, Recent
  Pages (tree)    ← the workspace itself
  Explore         ← graph (people/projects/decisions), later: databases
  ─────────
  Settings        ← Members, Integrations (MCP), Voice, Appearance, Admin ▸ Responsible AI, Evaluation
⌘K               ← content search + actions (New page, Ask…, Delegate…)
```

- **One assistant surface.** Ask, Delegate and Talk become modes of the same composer and thread. The thread shows answers, runs and changesets inline. The supervisor chooses the workflow.
- **Pages show AI context inline:** related entities, "proposed changes for this page", and a "Keep this page up to date" action (the maintenance workflow).
- **Capture writes to pages.** The Inbox is a filter ("Unfiled") rather than a separate store.

---

## 16. Prioritized remediation roadmap

Complexity: S = under 1 day, M = 1–3 days, L = 1–2 weeks.

### P0: Product blockers

| #    | User problem                                              | Proposed solution                                                                                                                                                                                                                                                               | Files                                                                                                                                                              | Depends on | Size | Acceptance criteria                                                                                                            |
| ---- | --------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ---------- | ---- | ------------------------------------------------------------------------------------------------------------------------------ |
| P0-1 | Local setup silently breaks Delegate and Talk             | Add `COLLAB_INTERNAL_SECRET`, `MCP_ENCRYPTION_KEYS` and `VOICE_*` to `apps/api/.env.example` and `apps/collab/.env.example` with generation commands. Make the API fail fast or log an error at startup when agents are enabled without the document service. Add `make doctor` | `apps/api/src/devasya_api/core/config.py`, `documents/client.py`, `.env.example` files, `Makefile`                                                                 | –          | S    | A fresh `make setup && make dev-*` passes J8, J10 and J12 without manual env edits; missing config shows a clear admin message |
| P0-2 | Approving late fails the run                              | On resume from `waiting_approval`, start a new execution deadline (or exclude the waiting time)                                                                                                                                                                                 | `apps/api/src/devasya_api/agents/store.py:95-104`, `agents/service.py:247`, `agents/limits.py`                                                                     | –          | S–M  | Approve 10 min after proposal: changeset Applied **and** run Completed; regression test                                        |
| P0-3 | Failed runs show "Completed"                              | Derive the final status from step outcomes: all steps failed → `failed`, some failed → `completed_with_errors`. Fix the summary text                                                                                                                                            | `agents/graph.py` (summarize), `agents/multi/graph.py` (finalize), `features/delegate/run-state.ts`                                                                | –          | S    | J8b ends Failed with "Couldn't access the page (document service unavailable)"                                                 |
| P0-4 | The sweeper runs other environments' runs on your LLM key | Scope `_SWEEP`/`CLAIMABLE` to runs created for the worker's queue (store `queue_name` on `agent_runs`). Add a max age for `queued` runs. Add `AGENT_SWEEPER_ENABLED`                                                                                                            | `agents/store.py:66-81,211-219`, migration 0008, `workers/agent_settings.py`                                                                                       | migration  | M    | Starting `dev-agent` with e2e runs present leaves them untouched                                                               |
| P0-5 | Dev and e2e share one DB                                  | Point e2e at a separate database (`devasya_e2e`) created by the fresh-db script                                                                                                                                                                                                 | `apps/web/playwright.config.ts`, `scripts/fresh-db-check.sh`, `Makefile`                                                                                           | –          | M    | `make e2e` creates no rows in `devasya`                                                                                        |
| P0-6 | The landing page is a dead end                            | Change the default route to `/pages`, later Home (P1-1). Remove all milestone badges from user-visible copy. Hide Databases and Brief from nav                                                                                                                                  | `app/page.tsx`, `lib/auth/safe-redirect.ts:2`, `features/shell/nav-config.ts`, `inbox-view.tsx`, `settings-view.tsx`, `packages/ui/src/components/empty-state.tsx` | –          | S    | No string matching `M[1-8]` or "Coming in" is visible anywhere; a new user's first screen has a working primary action         |

### P1: Core experience

| #    | User problem                        | Proposed solution                                                                                                                                     | Files                                                                                                  | Depends on                      | Size | Acceptance criteria                                                                                                       |
| ---- | ----------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------ | ------------------------------- | ---- | ------------------------------------------------------------------------------------------------------------------------- |
| P1-1 | No obvious start; four assistants   | Home with a single composer (Ask/Delegate/Talk modes), Needs review (pending changesets), Recent pages                                                | new `features/home/*`, reuse `features/ask`, `features/delegate`, `features/talk`, `use-changesets.ts` | P0-6                            | L    | A new user can ask, delegate and approve without visiting another nav item                                                |
| P1-2 | Can't get information in            | Quick capture: text note → new page or append to an "Unfiled" page; Markdown/text file upload → page (no object store needed initially)               | new `api/v1/capture.py`, collab document apply, `features/inbox`                                       | P0-1                            | M–L  | Paste text or drop a `.md` → searchable and askable within 10 s                                                           |
| P1-3 | Empty workspace makes AI useless    | Optional sample workspace on first run, plus "Import Markdown folder"                                                                                 | bootstrap service, seed content, `features/pages`                                                      | P1-2                            | M    | First-run Ask returns a cited answer in under 1 minute                                                                    |
| P1-4 | Delegate quality unknown            | Run a bounded **live** agent eval (10–20 tasks) in the app path, with pacing and the fail-fast guard already built for Ask                            | `agents/evaluation.py`, the live-eval plan doc                                                         | P0-2, P0-3, P0-4, your approval | M    | Published live success rate and failure taxonomy                                                                          |
| P1-5 | The workflow picker confuses users  | Remove the picker; let the supervisor route. Expose "Update this page" on pages for maintenance                                                       | `features/delegate/task-composer`, `features/workflows/workflows.ts`, page header                      | P1-4                            | M    | No workflow choice in the UI; maintenance reachable from a page                                                           |
| P1-6 | ⌘K doesn't search                   | Add content search and actions to the palette; retire the `/search` page or keep it as advanced                                                       | `features/command-palette/command-palette.tsx`, `lib/api/search.ts`                                    | –                               | M    | ⌘K "supabase" opens the block                                                                                             |
| P1-7 | Graph extraction errors on page one | Turn on LLM extraction behind a budget, or tighten the heuristics (verbs as names, person detection, decisions, dates); measure on real-looking notes | `apps/api/src/devasya_api/graph/extract.py`                                                            | P1-4 for LLM                    | M    | The 4-sentence Atlas page yields Priya Sharma (Person), the Supabase decision and the March 14 date, with no false Person |
| P1-8 | Errors take down the whole app      | Add per-route `error.tsx`/`loading.tsx`; fix the infinite spinners                                                                                    | `apps/web/src/app/(app)/**`                                                                            | –                               | S    | A forced render error shows an in-shell error with Retry                                                                  |

### P2: Performance and polish

| #    | User problem                      | Proposed solution                                                                                                                                     | Files                                                                                       | Depends on | Size | Acceptance criteria                                               |
| ---- | --------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------- | ---------- | ---- | ----------------------------------------------------------------- |
| P2-1 | "Feels slow"                      | Run reviews on a production build; document `make dev-prod`                                                                                           | `Makefile`, README                                                                          | –          | S    | Route FCP under 100 ms locally                                    |
| P2-2 | 13 s cold start, 3 s first search | `HF_HUB_OFFLINE=1` after first download; warm the search path at start; readiness endpoint used by the UI                                             | `main.py` warm-up, `knowledge/providers.py`, `.env.example`                                 | –          | S    | First search after start under 500 ms; start works offline        |
| P2-3 | Editor opens slowly               | One dynamic import; prefetch on tree hover; trim the emoji/Mantine chunk                                                                              | `features/pages/page-view.tsx:25`, `features/editor/page-editor.tsx:9`                      | –          | M    | Editor ready under 400 ms prod; editor chunk under 250 KB gz      |
| P2-4 | Run page idle about 1 s           | Flush persisted events immediately on SSE connect                                                                                                     | `api/v1/agents.py` events stream                                                            | –          | S    | First event under 150 ms                                          |
| P2-5 | Developer artefacts               | Hide rank/score, version badges, API status, search modes, the graph toggle, raw JSON and provider names behind a debug flag; give voices human names | listed in §10                                                                               | –          | S–M  | No monospace ids or hashes outside Settings → Admin               |
| P2-6 | Accessibility and layout bugs     | Fix the editor label violations, the RAI scroll region, the graph input width and the CSP inline-style error                                          | `features/editor`, `features/graph/graph-view.tsx`, `features/responsible-ai`, `lib/csp.ts` | –          | S    | axe 0 violations on all routes; no console errors on the journeys |

### P3: Advanced capabilities

| #    | User problem                                  | Proposed solution                                                                                                 | Depends on | Size | Acceptance criteria                                                                        |
| ---- | --------------------------------------------- | ----------------------------------------------------------------------------------------------------------------- | ---------- | ---- | ------------------------------------------------------------------------------------------ |
| P3-1 | No "keeps itself up to date"                  | Automatic living-page proposals on new captures (maintenance workflow triggered by the outbox, batched, budgeted) | P1-2, P1-4 | L    | New capture about project X → pending "Current state" changeset on X within 1 minute       |
| P3-2 | No daily brief                                | Brief generated from changes, open decisions and pending changesets, with citations                               | P3-1       | L    | Daily brief page with ≥3 cited items on a sample workspace                                 |
| P3-3 | Databases                                     | Typed collections with table/board views (spec pillar 6)                                                          | –          | L    | Tasks proposed by Delegate land in a board                                                 |
| P3-4 | Remote MCP clients                            | Public HTTPS deployment, OAuth for MCP, tested with Claude Desktop and Cursor                                     | deployment | L    | Spec demo step 5 passes                                                                    |
| P3-5 | Voice in the real world                       | Physical-mic and human-voice test, Hinglish set, hosted ASR option                                                | P0-1       | M    | WER on 30 human utterances reported; time to first spoken reply including the LLM measured |
| P3-6 | Deeper GraphRAG, analytics, fine-tuned models | Only after live evals show a need                                                                                 | P1-4, P1-7 | L    | Live A/B shows an improvement in answer quality                                            |

**Stop building for now:** new multi-agent workflows, graph analytics, more Responsible AI dashboards, model fine-tuning, and evaluation dashboards. None of them reaches a user until P0 and P1 land.
