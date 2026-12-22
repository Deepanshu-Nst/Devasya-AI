# V0/V1 final report

Branch `m4-m5-agents-voice`, uncommitted on top of `bed9dd5`. Plan:
`V0_V1_PRODUCT_SIMPLIFICATION_PLAN.md`. Details: `V0_V1_IMPLEMENTATION.md`.
`docs/PRODUCT_SPEC.md` is untouched and still untracked.

## Status in one paragraph

The product is now one chat:

- The chat at `/ask` is the home screen, with one composer for text, files, commands and
  voice.
- Devasya answers general questions from the model when the workspace has nothing relevant,
  and cites pages when it does.
- Saving and tasks happen from the same box and are recorded in the conversation.
- Proposed changes are approved, rejected and undone inline.
- The sidebar has Home, Conversations, Pages and Search. Review appears only while changes
  wait.
- Developer surfaces moved to Settings → Advanced.

Static checks and unit tests pass. **No browser journey, Playwright spec or API integration
test was run in this session.** The Kiro sandbox started blocking localhost: HTTP requests get
"Blocked by Kiro sandbox network policy: localhost", and binding a local port fails with
"Operation not permitted". Because of that this report contains no screenshots and no journey
results. The specs to produce them are written and ready (see "How to finish verification").

## Test results (this session)

| Check | Result |
|---|---|
| API unit (`pytest tests/unit`) | 759 passed. The tests that failed all need local sockets or local model loading (MCP interop/SSRF, NLI grounding, local ASR). They were blocked by the sandbox and passed at `bed9dd5`. |
| API `ruff check`, `ruff format --check`, `mypy src` | Clean (233 files) |
| API integration (`test_ask_hybrid.py`, `test_conversation_actions.py`, the existing suite) | **Not run**: Postgres and Redis on localhost are blocked |
| Web `vitest run` | 75 files, 548 tests passed |
| Web `tsc --noEmit`, `eslint .`, `prettier --check src e2e` | Clean |
| Web production build | **Not completed**: `next build` stalled with no output for 9 minutes under the sandbox and was stopped. Build it again with localhost allowed. |
| Playwright (`make e2e`), including the new `e2e/v0v1-journeys.spec.ts` | **Not run** (localhost blocked). The specs typecheck and lint. |
| Secret scan (`scripts/check-secrets.sh`) | Passed |

## Journeys

The journeys are implemented in `apps/web/e2e/v0v1-journeys.spec.ts`. Journeys 1–10 and 12
run as one test for a fresh mock user, with a screenshot per step when `E2E_SCREENSHOTS_DIR`
is set. Journey 11 runs with real local voice and a fake microphone fed with a recorded WAV.

| # | Journey | Implemented in the product | Verified in a browser |
|---|---|---|---|
| 1 | New user understands what to do | Chat landing with greeting, composer and starters; minimal sidebar | No |
| 2 | General question, empty workspace | Hybrid general answer, "General answer · not from your pages" | No (integration test written) |
| 3 | Capture | "Save: …" → page and a "Saved as a page" row in the thread | No |
| 4 | Create and edit a page | Unchanged Pages editor; tree moved to the Pages layout | No |
| 5–6 | Workspace question with citation | Hybrid prompt, validated `[S#]`, "From your pages" row | No (integration test written) |
| 7–8 | Not in workspace, no pretence | General label, no sources, stray markers stripped | No (integration test written) |
| 9 | Ask to update a page | Task wording → task card in the thread | No |
| 10 | Review, approve, undo | Inline diff with Approve/Reject, then Undo, through the existing changeset API | No |
| 11 | Voice in the composer | Mic → voice session in the same conversation | No |
| 12 | Search captured information | `/search` and the palette; caches invalidated after saving | No |

## Provider configuration

| Integration | State on this machine | Tested this session |
|---|---|---|
| LLM | `LLM_PROVIDER=groq`, model `openai/gpt-oss-120b` (real key in `apps/api/.env`) | No. Unit and integration tests use a fake LLM, e2e uses the simulated LLM `e2e/support/mock-llm-server.ts`. |
| Embeddings and reranker | Local models are cached | No |
| Voice | Dev `.env` has voice disabled. The Playwright config enables REAL local faster-whisper (`base.en`, cached) and Kokoro (cached). | No |
| MCP server and client | Code unchanged. The tokens and external-server UI moved to "Connected apps". | No (the `mcp.spec.ts` and `integrations.spec.ts` specs were updated, not run) |
| Collab document service | Running locally (`make dev-collab`) | No |

Nothing in this report claims that live AI, voice, MCP or external integrations work. None of
them was exercised in this session.

## Known limitations

1. **Voice only answers.** Spoken turns go straight to Ask. They don't go through the
   composer's save/task routing. A spoken change request now gets a plain reply ("I can't do
   that by voice yet. Type it in the message box…"). The old reply asked the user to switch to
   a "Delegate mode" that no longer exists. Saying "save this" gets an ordinary answer. Routing
   voice transcripts through `routeMessage` is the next step.
2. **Routing uses rules, not a model.** It is predictable and testable, and anything unclear
   gets a normal answer. Some edge wording, for example "Create a list of …", becomes a task;
   the hint line above the box and "Just ask instead" let the user correct it before sending.
3. **"General" versus "workspace" depends on citations.** An answer is marked "workspace" when
   at least one validated citation remains. Whether the model keeps general knowledge separate
   inside a cited answer depends on the prompt and wasn't measured with the live model.
4. **Quoted context in tasks.** When a task refers back to the last answer, the answer is
   passed as quoted context. That answer may itself carry text from notes. The agent's own
   untrusted-data handling and the approval step still apply.
5. **Graph context panel.** It is no longer shown for new answers. Graph retrieval still runs
   when it is enabled on the server.
6. **Removed UI coverage.** Voice tasks, the voice mute button, the Talk page extras, the
   workflow picker and the run history list are gone from the UI, and their e2e coverage was
   removed with them. Maintenance tasks can only be started through the API.
7. **Local web build points at the hosted API.** `apps/web/.env.local` still sets
   `NEXT_PUBLIC_API_BASE_URL` to the hosted API. Local builds need
   `NEXT_PUBLIC_API_BASE_URL=http://localhost:8000`.

## Remaining blockers

1. The sandbox blocks localhost, which prevents the integration tests, Playwright, the live
   journeys and screenshots.
2. Live verification with Groq (journeys 2, 5–8) needs the stack reachable and your approval
   to spend quota.

## How to finish verification (once localhost is allowed)

```sh
source /tmp/itest-env.sh && (cd apps/api && uv run pytest -m integration -q)
make e2e                                   # includes e2e/v0v1-journeys.spec.ts
E2E_SCREENSHOTS_DIR=docs/milestones/v0v1-screens \
  pnpm --filter web exec playwright test e2e/v0v1-journeys.spec.ts e2e/screenshots.spec.ts
```

Then add the results and screenshots to this report.
