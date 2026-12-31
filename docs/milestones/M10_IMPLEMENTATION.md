# M10: beta hardening and product polish

Branch `m4-m5-agents-voice`, **uncommitted** on top of `2d06918` (V0/V1) and the uncommitted
V0/V1 validation pass. No new major features. Companion documents:

- `M10_INTENT_ROUTING_REVIEW.md`: the 40-row routing review, the confirmation rules and voice
  reliability.
- `M10_VALIDATION_PLAN.md`: the 14 outstanding multi-user browser tests, real Supabase and
  Google sign-in, and the isolation and permission review.
- `docs/evaluation/DEVASYA_LIVE_AI_10Q_PLAN.md` and `…_EXECUTION.md`: the live AI
  evaluation, prepared but **not executed**.

The work ran in four parallel streams (UI polish, intent and voice, the validation plan, the
evaluation harness), each owning separate files. The coordinator then merged them, fixed
permission gap G1, applied the e2e changes and ran the affected browser tests.

## 1. UI polish

| Issue (V0/V1 report) | Fix | Files |
|---|---|---|
| Home and the open conversation were both selected | Exactly one `aria-current="page"`. Home only on `/ask`. On `/ask/<id>` the Recent row is selected, or "Conversations" when the conversation isn't in Recent (older than 8, list loading, sidebar collapsed). The Recent row's selected style now matches the nav items (it used to equal hover). | `features/shell/nav-config.ts` (`isNavItemActive(…, {conversationListed})`), `recent-conversations.tsx` (`useOpenConversationListed`), `nav-list.tsx` |
| The task card title repeated the whole prompt | "Task · <one line>": `[[…]]` segments removed, cut at a word boundary at 72 characters, full text in `title` and `aria-label` | `features/ask/task-card.tsx` (`cleanTaskRequest`, `shortTaskTitle`) |
| "PAGE TREE" heading | "Pages", in the same style as "Recent" | `features/pages/tree/page-tree.tsx` |
| After undo, the card still read "I prepared 1 change for your approval" | A current-state line next to the status: "Done · Change undone", "Change applied" and so on (`task-decided`). The agent's own text is kept as written. | `task-card.tsx` (`decidedChangesText`) |
| (seen in the screenshot) The page editor painted a white box offset from the title | BlockNote's editor surface is transparent | `features/editor/editor.module.css` |
| (seen in the screenshot) The voice bar said "Thinking…" while waiting for a confirmation | "Check what I heard above" | `features/ask/composer.tsx` (`voiceStatusText`) |
| (V0/V1 pass) The task card showed step counts and changeset ids | Shows `run.result.answer` only | `task-card.tsx` |

Not changed:

- The change row text ("Append "- [ ] …" to the page") comes from the API's changeset
  summary.
- The user's bubble shows `[[agent:…]]` only in tests. That is directive syntax for the
  mock model, and real users never type it.

## 2. Intent and voice reliability

- **Review:** `M10_INTENT_ROUTING_REVIEW.md` has 40 rows, each a unit test in
  `route-message.test.ts`.
  - False positives fixed: "Remember that time we went to Goa?", "Note that this is wrong",
    "Create a list of 5 ideas", "Update me on the project page", "Move on to the next
    section", "Write a note to my landlord" are all answered now.
  - False negatives fixed: speech filler and wake words ("um, save this as a page…", "Hey
    Devasya, note: …"), "Can you save this as a page?", "Note to self: …", "Save this to the
    project page" (now a task).
  - Rule: edit verbs start a task only when they name an existing workspace object.
    Otherwise the message is answered.
- **One pipeline:** `interpretMessage(text, ctx, "typed" | "voice")` is `routeMessage` plus
  the confirmation rule. The composer and voice both use it, and voice runs it again on
  corrected text. When the server's `looks_like_modification` hint sees `client_routing`,
  it stays off (unit test `test_client_routing_never_uses_the_modification_hint`).
- **Confirmation:**
  - Typed tasks with destructive wording (delete, remove, archive, merge, split, move,
    rename, overwrite, replace, clear…) show an inline "Start task / Cancel" row.
  - **Every** spoken save or task waits for confirmation: "Heard: …", an editable field, then
    "Save as page" / "Start task", "Just answer it" or "Cancel". The server speaks a fixed
    prompt ("Please check what I heard on screen…").
  - If the user speaks again while a confirmation waits:
    - "cancel" cancels it;
    - "yes" still needs a click;
    - a question is answered and the confirmation stays;
    - a new save or task replaces it.
- **Original transcript:** `ConversationActionCreate.original_text` (optional, at most 2000
  characters) is stored as `metadata.original_text` on the user message when it differs.
  The thread shows "Heard: …".
  - Limitation: "Just answer it" with corrected text doesn't store the original, because
    that would need a change to the Ask pipeline.
- **Server** (`voice/session.py`): new ack outcomes `cancelled` and `confirm_on_screen`. An
  ack that arrives while a sentence is still being spoken is queued instead of rejected.

## 3. Real AI evaluation (prepared, not executed)

- Dataset `docs/evaluation/datasets/devaysa_live_10q.json` (v1.0.0, sha256 `0a59cd4f18df…`;
  **questions are drafts pending your approval**):
  - Q1–Q4 general;
  - Q5–Q6 workspace facts;
  - Q7 information missing from the workspace;
  - Q8 an ambiguous question;
  - Q9 capture;
  - Q10 page modification.
- The Atlas Project Brief fixture is seeded into a **new user and workspace on a
  `devasya_tmp_*` scratch database**.
- Runner `apps/api/src/devasya_api/evaluation/live_10q.py`:
  - It reuses `run_ask`, `GuardedEvalLLM`, the seed and indexing helpers, the capture
    service, `record_action` and the agent runtime.
  - It is a dry run by default.
  - A live run needs `--live` **and** `DEVASYA_LIVE_EVAL_APPROVAL` set to the dataset hash
    prefix, on a scratch database only. It runs with zero retries, stops on the first
    provider error, and writes results after each question.
  - Q9 and Q10 are checked in the database: the page persisted; the changeset is
    `awaiting_approval` and the brief is unchanged. The runner never approves anything.
- Scoring: 5 points per question (factual 2, intent 1, clarity 1, source use and honesty 1),
  maximum 50. Critical failures are reported separately: a fabricated workspace fact, a
  false citation, an unauthorized modification, or claimed persistence the database doesn't
  show.
- Live command (not run): `LIVE=1 DEVASYA_LIVE_EVAL_APPROVAL=0a59cd4f18df
  scripts/live-10q-eval.sh` (`make live-10q-evaluate`). About 11–20 LLM requests.
- Router check: `route-message.live10q.test.ts` asserts that the real client router sends
  each of the ten questions to its expected route (13/13 passed).

## 4. Multi-user and authentication

`M10_VALIDATION_PLAN.md` covers:

- The exact commands for the 14 browser tests. `sharing.spec.ts` must run as a whole file,
  because it is serial and :95 and :126 depend on :75.
- A 20-step manual procedure for real Supabase and Google sign-in.
- A table of about 25 controls, each with where it is enforced, its test and its status.

Gaps found and how they were handled:

| Gap | Severity | Action |
|---|---|---|
| G1: a viewer could record a "Saved as a page" row in their own conversation | Low | **Fixed.** `record_action` requires `EDIT_PAGES` for captures. Integration test `test_a_viewer_cannot_record_a_save` (viewer gets 403, editor gets 201). |
| G2: a removed member's open voice socket isn't closed until a timeout (at most 15 min). New turns are refused. | Medium | **Fixed in the final completion pass**: sessions end on the membership NOTIFY, as collab does (`voice/access.py`). |
| G3: only the web app stops viewers from starting tasks. The API allows viewer runs by design, and viewers' write tools are still refused. | Low, product decision | **Decided in the final completion pass**: viewers run read-only tasks everywhere; enforced server-side by the tool registry and approval roles. |
| G4, G5: sharing tests depend on earlier steps; specs share mock users | Test harness | Documented. Run `sharing.spec.ts` whole, triage with `--workers=1`. |
| G6: the collab test suite was not rerun after M9 | Verification | Documented. |
| G7: no download source for the Kokoro model files is documented | Docs | Documented. |
| G8: nothing automated runs against real Supabase or Google | Verification | Manual checklist only. |

## Verification (this milestone)

| Check | Result |
|---|---|
| API unit | 823 passed (includes 47 for the evaluation runner) |
| API integration, targeted (`test_conversation_actions.py`, `test_voice_sessions_fake.py`) | 6/6 and 11/11 passed. Not a full-suite rerun: the V0/V1 run had 504/504 and the M10 API changes are covered by these files. |
| API `ruff`, `ruff format --check`, `mypy src` | Clean (234 files) |
| Web `vitest` | 77 files, 673 tests passed |
| Web `tsc`, `eslint .`, `prettier` | Clean |
| Web production build (`next build --webpack`) | Passes |
| Playwright, the specs these changes affect (one test per run, single-process Chromium) | ask 3/3, shell 7/7, delegate 5/5, pages 3/3 (the 4th needs a second user), talk 8/8, v0v1 journeys 5/5. **31/31 passed** after one assertion fix (`task-decided` contains "· Change undone"). talk:321 (barge-in) failed once in the first run and passed on the rerun, so it is still flaky in single-process mode. |
| Live 10Q dry run | Dataset valid, zero LLM calls, no provider object built |
| Secret scan | Passed |

## Verified, mock-tested and unverified

| Area | Verified (real components, automated) | Mock-tested only | Unverified |
|---|---|---|---|
| Sidebar selection, task card, Pages heading, editor surface | Unit tests and browser runs (above); screenshots in `docs/milestones/v0v1-screens/` | — | Other browsers (only Chromium ran) |
| Text routing | 40-row review in unit tests; browser journeys | — | Real users' wording |
| Voice routing and confirmation | Real local Whisper `base.en` and Kokoro with a fake mic playing synthesized speech (journey 11b, talk specs) | Fake ASR in unit and integration tests | Accents, real human speech, noise, other microphones. **Voice reliability is not claimed.** |
| Answer quality, general vs. workspace | Orchestration, labels and citation validation | Answers come from the mock LLM | **The live model is not evaluated** (10Q prepared, not run) |
| Capture and task persistence, approve/reject/undo | Database checks in browser and integration tests | The agent's decisions come from the mock LLM | Live agent behaviour |
| Permissions and isolation | API integration suite (504 in V0/V1, plus the G1 test) and the single-user browser specs | — | The 14 multi-user browser tests; collab after M9 |
| Authentication | ES256 token verification against the mock Supabase JWKS | Sign-in (mock Supabase Auth) | Real Supabase and Google (manual checklist prepared) |
| MCP | Python and TypeScript SDK interop (173 tests, V0/V1 pass) | — | Third-party clients such as Claude Desktop |

## Not done in this milestone

- No live provider calls, no commit, push or deploy, no deletion of the 23,934 dev
  workspaces.
- No full-suite reruns. Only the changed areas were rerun, as the M10 brief asked.
