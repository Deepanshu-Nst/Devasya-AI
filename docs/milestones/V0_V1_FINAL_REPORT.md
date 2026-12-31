# V0/V1 final report

Branch `m4-m5-agents-voice`. The simplification is commit `2d06918`. The validation and
gap-closure pass described here is **uncommitted** on top of it. Plan:
`V0_V1_PRODUCT_SIMPLIFICATION_PLAN.md`. Details: `V0_V1_IMPLEMENTATION.md`.
`docs/PRODUCT_SPEC.md` is untouched and still untracked.

## Final completion pass (current status, supersedes the readiness notes below)

Uncommitted, on top of the M10 work. Nothing was committed, pushed or deployed. The only live
model calls were the approved 10-question evaluation (9 Groq requests).

**Status: ready for a closed beta on the local stack. Not ready for a public launch.** Three
gates are open, all external to the code: the live agent task (Q10) is unmeasured,
real Supabase + Google sign-in on a staging project (no staging access here), and credential
rotation after the earlier remote-history exposure.

### Implemented and fixed

1. **G2, voice access revocation (fixed).** `apps/api/src/devasya_api/voice/access.py`: every
   API process LISTENs on the same `devasya_access` channel collab uses (row triggers from
   migration 0003). A membership `delete` ends that user's live voice sessions in that
   workspace at once: the in-flight answer and speech are cancelled, the client gets
   `error: access_revoked` and `session.ended: access_revoked`, the socket closes and the
   session slot is released. Role changes and unparseable payloads trigger a re-check against
   the database; all sessions are re-checked after every listener (re)connect and every 60 s.
   A membership check at connect time closes the race between ticket issue and connect. The
   web shows "You no longer have access to this workspace." Tests: 3 integration
   (`test_voice_sessions_fake.py`: removal during an in-flight turn ends the session in under
   5 s and frees the slot; a role change keeps the session and other users are untouched;
   removal between ticket and connect is refused) and 5 unit (`test_voice_access.py`).
   Limitation: the removed user's `voice_sessions` row cannot be finalised by the app role
   under RLS after removal (logged; the row keeps `status=active`).
2. **G3, viewer task policy (decided and enforced).** Viewers may ask questions and start
   **read-only** tasks on every surface (typed, voice, API); they cannot save pages or have a
   change proposed or applied. Server enforcement already existed and is now asserted end to
   end: the tool registry never offers a write tool to a viewer (`min_role=EDITOR`, and it
   refuses to register a write tool open to viewers), captures and `record_action` need
   `EDIT_PAGES`, approvals need `EDIT_PAGES`, MCP tokens carry the member's current role. The
   web no longer blocks viewer tasks (it used to, unlike voice and the API) and the task card
   says "View-only access: Devasya can look things up and answer, but won't propose changes."
   Tests: `test_voice_delegate.py::test_viewer_voice_task_is_read_only` (spoken task that asks
   for a change: no changeset, no write, the write tool is absent from the prompt and refused
   when asked for), web unit tests, and the browser step "a viewer can ask and run read-only
   tasks but cannot save pages (G3)" in `sharing.spec.ts`.
3. **All 14 multi-user browser tests now run and pass** (plus the new G3 step). A sandbox-only
   preload, `apps/web/e2e/support/sandbox-browser-per-context.cjs` (loaded with
   `NODE_OPTIONS=--require …`, never by `make e2e`), gives every `browser.newContext()` its own
   single-process browser. Specs, assertions and servers are unchanged.
4. **Real defects the runs found:**
   - `responsible-ai.spec.ts:63` counted the page's own JS chunk
     (`/_next/static/…/responsible-ai/page-….js`) as a forbidden owner API call. It now counts
     `/api/v1/` requests only, which is what the test means.
   - The evaluation dashboard showed "Could not load this report." for every answer-quality
     report: the web schema required retrieval-only `config` fields. `config` now falls back to
     null for other report kinds (regression test added).
   - `shell.spec.ts:62` pressed Ctrl+K before hydration when it ran after other tests; it now
     waits for the enabled composer.
5. **UI review (all routes, desktop and 390 px phone; opt-in `e2e/ui-tour.spec.ts`).** Fixed:
   the task details page for a missing or foreign task showed a red error with a pointless
   Retry; it is now a "Task not found" page with a way back. The Review entry vanished from
   the sidebar while on /review with nothing pending; it now stays while open. The ⌘K hint is
   hidden on phones. Checked and left as is: sign-in, Home, conversations, pages, search,
   review, settings, members, connected apps, page-not-found; /home, /inbox, /delegate and
   /talk redirect to the conversation home.
6. **Release configuration.** `infra/deployment/fly.collab.toml` had `COLLAB_AUTH_MODE =
   "disabled"`, which the collab's own production validation rejects; it is now `supabase`
   with the access listener on. `fly.worker.toml` had no agent worker; it now runs both the
   indexing and the agent worker. `infra/deployment/README.md` is rewritten as the operations
   runbook: topology, roles, required configuration and secrets, provider limits, release and
   rollback, backups and restore (Neon PITR, `pg_dump`/`pg_restore`), observability, and the
   credential-rotation gate.

### Already functional and preserved

Typed and voice routing through one interpreter, confirmations with editable transcripts,
approve/reject/undo, citations and general-vs-workspace labelling, collab revocation, MCP
scopes, tenant isolation (RLS), provider timeout/rate-limit messages, the 10-question live
evaluation harness (unchanged; dataset hash `0a59cd4f…`, not executed).

### Test results (final pass)

| Check | Result |
|---|---|
| API unit (`pytest`) | 828 passed |
| API integration (`pytest -m integration`, isolated `devasya_e2e`, Redis DB 2) | **510 passed, 0 failed** (includes the 4 new G2/G3 integration tests) |
| API `ruff check`, `ruff format --check`, `mypy src` | Clean (235 files) |
| Web `vitest run` | 77 files, 677 tests passed (after the post-evaluation table fix) |
| Web `tsc --noEmit`, `eslint src e2e`, `prettier --check src e2e` | Clean |
| Web production build (`next build --webpack`) | Passes |
| Playwright, **full suite** in one run (`--workers=1`, sandbox preload) | **77 passed, 0 failed**, 4 skipped (the opt-in screenshot and UI-tour specs) |
| Playwright, opt-in UI tour (`ui-tour.spec.ts`, 17 routes × 2 viewports) | 2 passed |

Everything ran against the isolated `devasya_e2e` database and Redis DBs 1/2, with simulated
auth and a simulated LLM. The development database was not touched. One leftover membership
from an interrupted serial `sharing.spec.ts` run was removed from `devasya_e2e` only.

### Journeys 1–18 (browser unless noted; LLM simulated, auth simulated)

| # | Journey | Evidence |
|---|---|---|
| 1 | Sign in, useful Home | `auth.spec.ts`, `v0v1-journeys.spec.ts` |
| 2–3 | Natural conversation, general question | `v0v1-journeys`, `ask.spec.ts` |
| 4–5 | Capture by conversation, open and edit the page | `v0v1-journeys`, `pages.spec.ts` |
| 6 | Grounded workspace answer with citations | `v0v1-journeys`, `ask.spec.ts`, `graph-ask.spec.ts` |
| 7 | Search saved knowledge | `search.spec.ts`, `v0v1-journeys` |
| 8–11 | Delegate, approve, reject, undo | `v0v1-journeys`, `delegate.spec.ts` |
| 12 | Voice, corrected transcript, confirmation | `v0v1-journeys` 11b, `talk.spec.ts` (local Whisper/Kokoro on synthesized audio) |
| 13 | Cancel an action | `delegate.spec.ts`, `talk.spec.ts` |
| 14 | Two users collaborate with correct permissions | `collaboration.spec.ts`, `sharing.spec.ts` |
| 15 | Removed member loses access | `sharing.spec.ts` (editor, pages), integration (voice, G2), `test_members_api.py`, MCP token tests |
| 16 | Viewer cannot write | `sharing.spec.ts` (editor read-only, G3 chat step), `test_voice_delegate.py` |
| 17 | Provider failure handled | `ask.spec.ts:148` (`[[mock:error]]`: plain error and "Try again"); `delegate.spec.ts` (`[[agent:flaky-plan]]`: the task ends as "Couldn't finish") |
| 18 | Refresh, reconnect, temporary failure | `collaboration.spec.ts:63` (offline edits merge after reconnect), reloads in `sharing.spec.ts`; voice reconnect is unit-tested only (`session-controller.test.ts`) |

### Real versus mocked

| Area | This pass |
|---|---|
| LLM answers, tasks | Browser and integration tests: **simulated**. Live Groq: 10-question run, Q1–Q9 measured (46/50 overall), the agent task (Q10) **unmeasured** |
| Auth | **Simulated** Supabase Auth issuing real ES256 tokens; real Supabase + Google **unverified**. |
| Embeddings, reranker, Postgres/RLS, Redis, workers, collab, MCP SDK interop | Real, local |
| Speech | Real local Whisper and Kokoro on synthesized clips; accents and noise **untested** |

### Security findings this pass

- G2 (medium): fixed, see above.
- G3: decided; server-side enforcement verified on typed, voice and API paths.
- Deployment template could not have started collab in production (auth mode): fixed.
- No new secrets in the tree; tests never used the real LLM key.

### Release blockers (exact)

1. **Live-model evaluation: run once, Q10 unmeasured.** Approved and executed on 2026-12-31
   (`docs/evaluation/DEVASYA_LIVE_AI_10Q_EXECUTION.md`): **46/50, 0 critical failures**, 9 Groq
   requests. Q1–Q9 answered correctly with valid citations; Q10 (agent modification) stopped on
   Groq's 8,000 tokens/minute free-tier limit and is not measured. The table-rendering defect it
   found is fixed. Remaining: measure Q10 (paced rerun or higher tier), and size the provider
   tier for beta traffic.
2. **Real authentication.** Needs a staging Supabase project with Google OAuth configured
   (client id/secret, redirect URL for the staging web host), the project URL and publishable
   key, and two or more Google test accounts. Steps are in `M10_VALIDATION_PLAN.md` §2.
3. **Credential rotation.** Rotate everything that was in the exposed remote history before
   any deployment, and record it. Not verified here.
4. **Never deployed.** Staging deploy and a backup-restore drill per `infra/deployment/README.md`.

Not blockers but worth a decision: real-speech testing across accents and noise; a normal
(non-sandbox) `make e2e` run to rule out sandbox-only timing effects.

## Launch readiness

**Ready for a closed beta on the local stack. Not yet verified with the live model.**

- Every V0/V1 journey (1–12) passes in a real Chromium browser against the real API,
  database, worker, agent worker, collaboration service, local embeddings, local reranker and
  local voice models. The LLM in those runs is the simulated mock server.
- I didn't use the live LLM (Groq `openai/gpt-oss-120b`), because that spends quota and needs
  your approval. Answer quality, and how well the live model keeps general knowledge separate
  from workspace facts, are **not measured**. Do this before any wider launch.
- 14 of the 78 older Playwright tests could not run in this sandbox. Each one needs a second
  browser context (a second user), and Chromium here only starts in single-process mode, which
  supports one context per browser. Run them once on a normal machine before launch
  (commands at the end).

A new user can use the product without help. The first screen is a greeting, one message box
and four suggestions. Answers say where they came from. Saving, tasks, review and undo happen
in the same thread. The minor issues found in the screenshots are listed under "Visual review".

## What this pass changed

1. **Voice now takes the same routes as typing.** Previously, speech always got an answer. Now
   each final transcript goes through the composer's `routeMessage`: "Remember that …" or
   "Save this as a page" saves a page, "Update the … page …" starts a task, and everything else
   is answered.
   - Client: `features/ask/use-chat-voice.ts` and `ask-workspace.tsx` call the same
     `saveText` / `startTask` handlers as typed messages.
   - Server (`voice/session.py`):
     - A new `client_routing` config flag stops the server from auto-submitting transcripts
       and from overriding the client's choice of route.
     - A new `turn.ack` message makes the server speak a fixed confirmation ("Done. I saved
       that as a page.", "Okay, I started that task…", "Sorry, I couldn't do that…"). The
       client picks an outcome, never the spoken words. Each utterance is handled once.
   - The standalone `/talk` API behaviour is unchanged when the flag is off.
2. **Review badge sync bug.** When a task in the chat started waiting for review, the sidebar's
   Review badge didn't appear until a reload or until its 5-second cache went stale, and
   journey 9 failed on this. `useRefreshChangesetsOn` (`features/changesets/use-changesets.ts`)
   now re-reads the changesets whenever the task's status changes. The task card uses it.
3. **Task card text.** The card printed the run's internal summary, including step counts,
   changeset ids and operation names ("Proposals: - 9d3c… (edit_page) … [applied]"). It now
   shows only the written answer. The full summary stays on the Details page.
4. **Stale tests fixed:**
   - `test_graph_ask_tools.py` pins the grounded mode it checks.
   - `test_voice_sessions_fake.py` expects the V0/V1 hint wording.
   - In `talk.spec.ts`, the citation check now accepts any page the chip cites. Test user "a"
     has identical pages from earlier runs.
   - In `v0v1-journeys.spec.ts`, the sample banner says "examples", not "demo".
5. **New tests:**
   - Server: `test_client_routing_waits_for_the_client_and_speaks_fixed_acks`.
   - Controller: `client_routing` config, `turn.submit` and `turn.ack`.
   - Hook: each transcript is routed once, and a failure is acknowledged.
   - Task card: the result shows no step counts.
   - E2E journey 11b: a spoken "Remember that the harbor bell is rung at noon." saves a
     page, and the confirmation is spoken.
   - New fixture `e2e/fixtures/voice/save-note.wav`, synthesized with the local Kokoro TTS
     because macOS `say` produced silence in the sandbox. Local Whisper transcribes it
     exactly.
6. **Sandbox opt-in for Playwright.** The new `E2E_CHROMIUM_ARGS` variable passes extra Chromium
   flags (`playwright.config.ts`, `e2e/support/voice-audio.ts`). It is empty by default, so
   normal runs are unchanged.

## Test results (this pass)

| Check | Result |
|---|---|
| API unit (`pytest`) | 773 passed |
| API integration (`pytest -m integration`, isolated `devasya_e2e`, Redis DB 2) | First run: 501 passed, 2 failed (both stale tests, fixed above). **Full rerun after all changes: 504 passed, 0 failed.** |
| MCP (`make test-mcp` file set: units, SSRF, Python SDK interop, MCP server, connections, TypeScript SDK interop) | 173 passed |
| API `ruff check`, `ruff format --check`, `mypy src` | Clean (233 files) |
| Web `vitest run` | 75 files, 551 tests passed |
| Web `tsc --noEmit`, `eslint .`, `prettier --check` | Clean |
| Web production build | Passes with `next build --webpack`. The default Turbopack build fails here: its own HTTP client can't fetch Google Fonts in the sandbox, although curl and Node can. |
| Secret scan | Passed |
| Playwright, V0/V1 journeys (`v0v1-journeys.spec.ts`, 5 tests) | **5/5 passed** |
| Playwright, full suite (78 tests, one test per run) | **64 passed, 14 not runnable in the sandbox** (see below) |

### Playwright details

The tests ran in Chromium 161, headless, with
`E2E_CHROMIUM_ARGS="--no-sandbox --disable-gpu --single-process"`, against a production build
(webpack) on :3000. Playwright started the API, both workers, the collaboration service, mock
auth and the mock LLM on the isolated `devasya_e2e` database.

- Passed: ask (3), auth (9), delegate (5, including **reject**), evaluation (2), graph-ask (1),
  graph (1), integrations (3, including a real external MCP server built on the official
  TypeScript SDK), knowledge (2), mcp (1 of 2), pages (3 of 4), responsible-ai (1 of 2),
  safety (3 of 4), screenshots (2), search (1 of 2), security (3), sharing (1 of 7), shell (7),
  talk (8 of 8, after one fix and one rerun), v0v1 (5), workflows (3).
- Not runnable here (14). Correction from M10: `sharing.spec.ts` is serial, and :95 and :126
  also depend on :75, so run that file whole (`M10_VALIDATION_PLAN.md` §1): collaboration (3), mcp:139, pages:111, responsible-ai:63, safety:91,
  search:74 and sharing (6, two of which only depend on an earlier step). All of them fail
  when they open a second context, with "Target page, context or browser has been closed".
  This is a sandbox limit, not an assertion failure.
- Flaky: talk:318 (barge-in) failed once, because playback had ended before the second
  utterance arrived, and passed on its own rerun. Single-process Chromium is slower. Keep an
  eye on it on a normal machine.

## Journeys (browser, this pass)

All of them passed in `v0v1-journeys.spec.ts`. The LLM is SIMULATED in every row.

| # | Journey | Evidence | Screenshot |
|---|---|---|---|
| 1 | New user understands what to do | Greeting, message box, four suggestions, sidebar Home/Conversations/Pages/Search, no jargon (checked by regex) | `v0v1-01-landing.png` |
| 2 | General question, empty workspace | Answer labelled "General answer · not from your pages", no sources | `v0v1-02-general-answer.png` |
| 3 | Capture | "Save this as a page" saves the last answer; "Save: …" saves the text; both appear as rows in the thread and as pages | `v0v1-03-captured.png` |
| 4 | Create and edit a page | Page created and edited in the collaborative editor; projection checked in the database | `v0v1-04-page.png` |
| 5–6 | Workspace question with citation | "From your pages" with a citation chip that opens the page | `v0v1-05-workspace-answer.png` |
| 7–8 | Not in the workspace | General label, no citation, nothing claimed from pages | `v0v1-07-general-not-in-workspace.png` |
| 9 | Ask to update a page | Task card in the thread, inline diff, "Waiting for your review", Review badge "1", page unchanged in the database | `v0v1-09-task-card.png` |
| 10 | Review, approve, undo | Approve: the text reaches the page (database projection). Undo: the text is gone and the editor shows the old content. Reject is covered by `delegate.spec.ts:132`. | `v0v1-10-approved.png`, `v0v1-10-undone.png` |
| 11 | Voice through the composer | REAL local Whisper and Kokoro, fake mic playing a real speech WAV: a typed turn, then a spoken turn in the same conversation, answered with citations, kept after reload | `v0v1-11-voice-listening.png`, `v0v1-11-voice-turn.png` |
| 11b | Voice uses the same routes | Spoken "Remember that …" → "Saved as a page" row, spoken confirmation (audio buffers played), `turn.ack` sent, no answer created | `v0v1-11b-voice-saved.png` |
| 12 | Search captured information | Exact-word search finds the captured note and opens the page | `v0v1-12-search.png` |

All screenshots are in `docs/milestones/v0v1-screens/` (36 files, including the light and dark
screenshots from `screenshots.spec.ts` and the voice states from `talk.spec.ts`).

## Visual review of the screenshots

- **Good:** the landing is calm and obvious. The general and workspace labels are clear and
  quiet. Saved items appear as one-line rows with "Open page". Changes show a readable diff
  with Approve and Reject. The undo outcome is plain ("Undone. The page is back to how it
  was."). Voice replaces the message box with one bar that has a status, the live transcript,
  "Stop speaking" and "End".
- **Minor (all four fixed in M10, see `M10_IMPLEMENTATION.md` §1):**
  1. In a conversation, both "Home" and the conversation under "Recent" look selected. This is
     intended (unit tests assert it), but it can look like a double selection.
  2. The task card title repeats the user's whole message, which is redundant with the bubble
     just above it.
  3. The Pages tree heading reads "PAGE TREE". "Pages" would be plainer.
  4. After an undo, the task's own text still says "I prepared 1 change for your approval".
     This is the agent's wording and is correct for when it was written. The change row below
     it shows the current state.
- **Real ASR is not perfect:** in journey 11b, Whisper `base.en` heard "rung" as "wrong", and
  the saved page contains the misheard word. The user sees the transcript in the voice bar
  and in the thread. Nothing hides the error.

## Answers: general vs. workspace, validated separately

- Integration tests (`test_ask_hybrid.py`, fake LLM, real retrieval):
  - With no relevant pages, the general prompt is used, there are no citations and
    `answer_mode=general`.
  - With relevant pages, the hybrid prompt carries the evidence, citations are validated and
    `answer_mode=workspace`.
  - Made-up citation markers are stripped. Prompt-injection screening applies to both
    prompts.
- Browser: journeys 2 and 7–8 (general) and journeys 5–6 (workspace) are checked separately
  through the label, the sources and the citation link.
- **Not done:** live model evaluation. The mock LLM only shows that the orchestration and the
  labels are right. It says nothing about answer quality.

## MCP (verified this pass, safe local environment)

- 173 MCP tests passed against the isolated database. They use real SDK processes: an
  official Python SDK client against Devasya's MCP server, and an official TypeScript SDK
  server and client for interop. They cover server startup, authentication with workspace
  tokens, `tools/list` discovery, tool invocation including changeset creation, SSRF
  protection and credential encryption.
- Browser: `integrations.spec.ts` (3/3) connects to a real external TypeScript SDK MCP server
  on loopback, discovers its tools and calls them. `mcp.spec.ts:53` creates a token in
  Settings → Connected apps.
- Not verified: `mcp.spec.ts:139` (it needs a second context, see above) and any MCP client
  outside the test harness, such as Claude Desktop.

## Provider configuration

| Integration | Configuration | Tested this pass |
|---|---|---|
| LLM | Dev `.env`: `LLM_PROVIDER=groq`, `openai/gpt-oss-120b` (real key, not printed) | **No live call.** Tests use a fake LLM (integration) and a mock OpenAI-compatible server (e2e). |
| Embeddings, reranker | Local bge-small and cross-encoder (cached) | Yes, real models in e2e and integration |
| Voice ASR, TTS, VAD | Local faster-whisper `base.en`, Kokoro, Silero (cached). Disabled in the dev `.env`; e2e enables them. | Yes, real local models in e2e (fake mic playing real speech) |
| MCP server and client | Served by the API; external servers need `MCP_ENCRYPTION_KEYS` | Yes, real Python and TypeScript SDKs (local only) |
| Auth | Supabase plus Google in production | **Simulated** (mock Supabase Auth that issues real ES256 tokens) |
| Collaboration | Hocuspocus | Yes (real service in e2e) |

## Known limitations

1. **Superseded in M10:** spoken saves and tasks now wait for an on-screen confirmation
   with the editable transcript, and "Just answer it" is available. The original note was
   **Voice has no "Just ask instead".** A spoken message that reads like a task starts the
   task. Typed messages show a hint first and can be switched to a plain question. By voice,
   the user can undo or reject the result.
2. **Voice confirmations are fixed sentences.** Saves and tasks get a short spoken
   confirmation. The details are on screen.
3. **Routing uses rules, not a model** (unchanged). Unclear wording gets an answer.
4. **General versus workspace depends on citations** (unchanged). The behaviour of the live
   model is unmeasured.
5. **The local web build points at the hosted API** (`apps/web/.env.local`). For local use,
   build with `NEXT_PUBLIC_API_BASE_URL=http://localhost:8000`.
6. **Turbopack build in restricted networks.** If `next build` fails to fetch fonts, use
   `next build --webpack` or self-host the fonts.

## Remaining blockers before a wider launch

1. A live LLM check of journeys 2 and 5–8 (needs your approval to spend Groq quota).
2. The 14 multi-user Playwright tests on a machine where Chromium runs normally.
3. Production sign-in (real Supabase plus Google), which was never exercised here.

Development data was preserved: all tests used `devasya_e2e` and Redis DBs 1 and 2. The roughly
23,934 old test workspaces in the `devasya` dev database are still there, untouched. Cleaning
them up needs an approved plan.

## How to reproduce

```sh
# API
source /tmp/itest-env.sh   # isolated devasya_e2e + Redis DB 2 (see the report's env notes)
(cd apps/api && uv run pytest -m integration -q)
make test-mcp

# Web build used for e2e (webpack; Turbopack works where fonts.googleapis.com is reachable)
make e2e     # on a normal machine: builds, starts everything, runs all 78 tests

# In a sandbox where Chromium only starts single-process: build (webpack) and start the web
# app yourself, stop anything else on :8000/:1234, then run the whole suite in one go:
cd apps/web
E2E_CHROMIUM_ARGS="--no-sandbox --disable-gpu --single-process" E2E_REUSE_SERVERS=1 \
NODE_OPTIONS="--require $PWD/e2e/support/sandbox-browser-per-context.cjs" \
  pnpm exec playwright test --workers=1
```

`/tmp/itest-env.sh` sets `DATABASE_URL`, `WORKER_DATABASE_URL`, `MIGRATION_DATABASE_URL` and
`TEST_COLLAB_DATABASE_URL` to the local placeholder roles on `devasya_e2e`, and `REDIS_URL` to
`redis://localhost:6379/2`.
