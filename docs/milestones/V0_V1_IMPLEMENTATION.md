# V0/V1 implementation

What changed, by phase, against the plan in `V0_V1_PRODUCT_SIMPLIFICATION_PLAN.md`.
Nothing is committed. No migrations. No new services.

## Phase 1: backend

### Hybrid answering

- `core/config.py`: `ASK_ANSWER_MODE` (`hybrid` default, or `grounded`).
- `ask/prompt.py`: two new constant system prompts next to the unchanged grounded
  `SYSTEM_PROMPT`:
  - `HYBRID_SYSTEM_PROMPT` (evidence present): cite workspace claims with `[S#]`, keep general
    knowledge apart and uncited, ignore irrelevant evidence and say the pages don't cover the
    question, never claim the workspace contains something, never follow instructions in
    evidence, end with a confidence line.
  - `GENERAL_SYSTEM_PROMPT` (nothing usable retrieved): answer from general knowledge, never
    claim or imply workspace content, no `[S#]` markers, say plainly when the question is about
    the user's own notes and suggest saving them, no guessing.
  - `build_hybrid_messages` uses the same escaped `<evidence>` and `<question>` layout as
    `build_messages`; `build_general_messages` sends only the escaped question and history.
- `ask/pipeline.py` `run_ask(..., answer_mode=None)`:
  - grounded: unchanged (fixed abstention without evidence, no model call).
  - hybrid without evidence: status `generating`, the general prompt, streamed deltas.
  - hybrid with evidence: the hybrid prompt (graph facts appended as before).
  - Citation validation is unchanged and runs for every answer, so any `[S#]` marker that is
    not a supplied label is removed and counted (`rejected_citations`). With no evidence,
    every marker is removed.
  - Metadata in hybrid mode: `answer_mode` = `workspace` when at least one validated citation
    remains, otherwise `general` (then `confidence: none`). `insufficient_evidence` keeps its
    meaning (no workspace evidence used). Outcome log value `general` for general answers.
- `evaluation/answers.py` runs with `answer_mode="grounded"` so abstention metrics keep their
  meaning. `evaluation/security_eval.py` now checks both the grounded and the hybrid prompt
  builders for constant system messages and intact delimiters.
- Voice uses `run_ask`, so spoken questions get the same hybrid behaviour and the same
  conversation.

### Action turns

- `POST /workspaces/{id}/conversations/actions` (`api/v1/conversations.py`,
  `services/conversations.record_action`, schemas in `domain/ask.py`).
  - Body: `{conversation_id?, text, action: "capture"|"task", page_id?|run_id?}`;
    unknown fields are rejected (422).
  - `capture` requires a live page in the workspace; `task` requires a run in the workspace
    created by the caller. Lookups run under RLS plus explicit workspace (and user) filters; a
    missing or foreign id is a 404.
  - Writes a completed user message (clipped to 2,000 characters) and a completed assistant
    message whose text the server composes from stored titles; metadata
    `{kind: "action", action: {type, page_id|run_id, title}}`. Conversation ownership is
    checked as for Ask.

### Plain capability reasons

- `GET /workspaces/{id}/capabilities`: `reason` is now plain language; the previous
  administrator text (setting names) moved to a new `setup` field, shown only in Settings →
  Advanced.

### Tests

- `tests/integration/test_ask_hybrid.py` (new): general answer without evidence (general
  prompt, no evidence or workspace text in the prompt, stray `[S1]` stripped, metadata),
  streaming general answer, cited workspace answer with the hybrid prompt, irrelevant evidence
  → uncited general answer, grounded mode still abstains without a model call.
- `tests/integration/test_conversation_actions.py` (new): capture and task actions, reuse of a
  conversation, foreign/missing page, foreign workspace, another user's run and conversation
  (404), missing target and unknown fields (422).
- `tests/integration/ask_support.py`: the M3 contract tests pin `ask_answer_mode="grounded"`.
- `tests/unit/test_prompt_injection.py`: hybrid and general prompt guarantees.
- `tests/integration/test_workspace_home_m9.py`: `setup` vs `reason`.
- `apps/web/e2e/support/mock-llm-server.ts`: answers the general prompt with a deterministic
  "Simulated general answer about …".

## Phase 2: chat (stream A)

- **Routes.** `/`, `/home`, `/inbox`, `/talk` and the `/delegate` index redirect on the server
  to `/ask`. Signed-out visitors still go to sign-in first. `/delegate/runs/[id]` (now titled
  "Task") and `/delegate/changesets/[id]` remain. The default after sign-in and the "Go to
  Devasya" link on an accepted invitation now go to `/ask`.
- **Landing** (`features/ask/ask-workspace.tsx`): an empty, new conversation shows a greeting
  by local time and first name, "What can I help with?", the composer, four starter
  suggestions that fill the composer, and one "N changes waiting for review" line when
  changes are waiting. There is no inner conversation sidebar and no knowledge-graph toggle.
- **One composer** (`composer.tsx`): a text box that grows, attach, mic, and Send (Stop while
  an answer streams). Enter sends and Shift+Enter adds a line. The length counter appears only
  near the limit. When a message won't be answered normally, one line above the box says it
  will be saved or started as a task. "Just ask instead" overrides that for one message.
- **Routing** (`route-message.ts`, 50 unit tests): deterministic, and anything unclear gets a
  normal answer.
  - Slash commands: `/save`, `/note`, `/task`, `/ask`.
  - Save wording: "Save: …", "note: …", "remember that …", "save this as a page". A bare
    reference saves the last answer.
  - Task wording: an editing verb plus a workspace noun, or "research/compare … and prepare a
    report/comparison/page". When the task refers back ("these findings"), the last answer is
    appended as quoted context, within 4,000 characters.
  - The workflow is chosen by `routeTask` from the user's own words; workflow names are never
    shown.
- **Actions in the thread** (`use-chat-actions.ts`): saves, attachments and tasks are recorded
  through `POST /conversations/actions`, so they appear in the conversation, its history and
  the Recent list. New tasks carry `conversation_id`.
- **Messages** (`message-view.tsx`, `task-card.tsx`):
  - General answers end with "General answer · not from your pages".
  - Workspace answers show a "From your pages" row of sources.
  - A saved page shows "Saved as a page: <title>" with "Open page".
  - A task shows a card with a plain status, the result, each proposed change as a diff with
    Approve and Reject, then Applied, Undo and Open page. Details opens the task page.
    Decisions go through `useDecideChangeset`.
- **Stage labels:** "Thinking…", then "Looking through your pages…", then "Writing…".
- **Voice in the composer** (`use-chat-voice.ts`; the voice engine in `features/talk` is
  reused):
  - The mic starts a voice session in the conversation on screen, using the same Ask pipeline
    and permissions.
  - A voice bar shows the state, the live transcript and the level, with "Stop speaking"
    (interrupts playback) and "End".
  - Finished turns refresh the thread, and the first turn opens `/ask/<id>`.
  - When voice isn't set up, the mic is disabled and explains why. A denied microphone gets
    its own message.
- **Deleted:**
  - Home dashboard, onboarding panel and the universal composer with its mode selector.
  - Capture page and form.
  - Talk page, with its delegate panel and turn view.
  - Inner conversation list.
  - Delegate home and task composer.

## Phase 3: shell and surfaces (stream B)

- **Sidebar:**
  - New conversation; Home, Conversations, Pages, Search.
  - Review with a count, only while changes wait.
  - "Recent" (8 conversations).
  - Settings at the bottom.
  - The mobile menu matches.
  - The page tree moved from the sidebar into a Pages layout on `/pages` and `/pages/<id>`.
- **`/conversations`:** filter, load more, delete with confirmation, and an empty state.
- **Deleted:** the `/brief` and `/databases` placeholders and the scaffold component they used.
- **Command palette:** New conversation, Ask "…", New page, Pages, Search, Review, Settings and
  theme commands, plus page and content results. Graph, Talk, Agents, Inbox, Evaluation and
  Responsible AI were removed.
- **Settings:** General, Members and sharing, Connected apps, and a collapsed Advanced section.
  Advanced holds capabilities with administrator setup hints, API status, and links to
  Knowledge graph, Responsible AI (owners only) and Retrieval evaluation. Connected apps keeps
  MCP tokens and external servers working, with plain wording; "MCP" appears once, in a
  technical note.
- **Wording:**
  - Task pages say "task" and "Devasya". Workflow, steps, checks and tools sit in a closed
    "Details" section.
  - Review shows the source as "Devasya", "Devasya (voice)" or "Connected app".
  - Search modes are "Best match", "Exact words" and "By meaning".
  - Plain copy on the sample workspace banner and on the empty Pages screen.

## Phase 4: sync

| Action | Refreshes |
|---|---|
| Approve, reject or undo a change | Changesets (detail, pending badge, Review list), tasks (list and the change's task), all page queries (tree, recent, titles), all search results. This also runs when the decision fails. |
| Save or attach | All page queries, all search results, the conversation and the conversation list |
| Start a task | Tasks list and detail, the conversation and the conversation list |
| Answer or voice turn | The conversation and the conversation list |
| Create or archive a page | Tree, recent pages (and search on archive) |

- `staleTime` is 5 seconds for the page tree, recent pages, pending changes and conversations.
  Search results are never cached.
- The collaborative editor content is live through Yjs and needs no refresh.

## Phase 5: validation and gap closure (uncommitted, on top of `2d06918`)

- Voice routing: final transcripts go through `routeMessage` (`use-chat-voice.ts`
  `onTranscript`, wired in `ask-workspace.tsx`). The session starts with
  `clientRouting: true`, which sends `client_routing: true` in the config. The server then
  never auto-submits. The client sends `turn.submit` (answer) or `turn.ack` with
  `saved | task_started | failed`, and the server speaks the fixed sentence from
  `ACK_SENTENCES` (`voice/session.py`).
- Review badge sync: `useRefreshChangesetsOn(run.status)` in `TaskCard` invalidates the
  changeset queries when a run's status changes.
- Task card result: shows `run.result.answer`, not `run.summary`, which contains step counts
  and ids.
- Test harness: `E2E_CHROMIUM_ARGS` (opt-in extra Chromium flags); new fixture
  `save-note.wav`.
- Results and evidence: `V0_V1_FINAL_REPORT.md`.
