# V0/V1 product simplification plan

Status: plan, written before implementation. Inputs: `docs/PRODUCT_SPEC.md` (untracked, unchanged),
`docs/audits/DEVASYA_M1_M8_PRODUCT_REALITY_AUDIT.md`, `docs/milestones/M9_FINAL_REPORT.md`, and the
code on branch `m4-m5-agents-voice` at `bed9dd5`.

The product becomes one loop: **talk to Devasya, give it context, ask it to do things, review
what it changes.** Nothing new is built underneath. The work is in the orchestration of the Ask
pipeline, in the chat surface, and in removing surfaces from the normal user path.

## 1. Current screens

| Route | Purpose today | Problem |
|---|---|---|
| `/home` | Welcome copy, onboarding panel, universal composer with an Ask/Capture/Delegate selector, pending review, recent pages, activity | Describes features; three competing submit modes; "Ask" navigates away to `/ask`; answers are not on this screen |
| `/inbox` ("Capture") | Capture form and recent captures | Duplicates the composer's Capture mode |
| `/pages`, `/pages/[id]` | Page tree and collaborative editor | Fine; keep |
| `/ask`, `/ask/[id]` | Conversation list (inner sidebar) + thread + composer with a "Use knowledge graph" option | Grounded-only: no evidence means a fixed refusal; second sidebar; graph jargon |
| `/delegate`, `/delegate/runs/[id]`, `/delegate/changesets/[id]` | "Agents": task composer, workflow picker, run history, run detail with trace, changeset review | Exposes agents/workflows; separate from conversations |
| `/review` | All changesets awaiting approval | Fine as the single review list; keep, but not as a primary destination |
| `/talk` | Standalone voice session with its own delegate panel | Separate from the chat; voice is disabled on this server, so the page is a dead end |
| `/graph` | Knowledge graph explorer | No finished user workflow; jargon |
| `/responsible-ai` | Owner dashboard of safety signals and model versions | Developer/owner tooling |
| `/evaluation` | Retrieval benchmark dashboard (allow-listed users) | Developer tooling |
| `/brief`, `/databases` | Placeholders ("planned") | Unfinished; advertised in the app |
| `/search` | Full search results | Keep; reached from the sidebar and ⌘K |
| `/settings`, `/settings/members`, `/settings/integrations` | Appearance, members, MCP tokens and external MCP servers, a capability list, API status | Integrations copy is MCP jargon; capability list is developer-facing |

## 2. Remain, merge, hide, remove

| Surface | Decision |
|---|---|
| Home + Ask | **Merge** into one chat at `/ask` (Home in the sidebar). `/` and `/home` redirect there. The empty chat is the landing page: a greeting, the composer, a few starter prompts, and a quiet line for pending changes. |
| Universal composer + Ask composer | **Merge** into one composer: text, attach, microphone, send. One send button. No mode selector. |
| Capture (`/inbox`) | **Merge** into the composer ("save …", attach a file). `/inbox` redirects to `/ask`. Code reused. |
| Delegate (`/delegate`) | **Merge** into the composer for starting work; results appear in the thread as a task card with inline review. `/delegate/runs/[id]` stays as the "task details" page (linked from the card), without workflow or agent wording. `/delegate` index redirects to `/ask`. |
| Talk (`/talk`) | **Merge** into the composer's microphone. `/talk` redirects to `/ask`. The voice session controller, transport and playback are reused; the standalone page is removed. |
| Conversations | **Remain**, moved from the inner Ask sidebar into the app sidebar ("Recent") plus a full list at `/conversations`. |
| Pages, Search, Review | **Remain**. Review is reachable from the pending-changes badge in the sidebar, the chat, and task cards. |
| Graph explorer, Responsible AI, Evaluation | **Hide**: removed from navigation and the command palette, linked only from Settings → Advanced. Code and APIs untouched. |
| "Use knowledge graph" option | **Hide**: the server default applies. |
| Workflow picker, execution trace wording | **Hide** behind "Details" on the task page; the route picks the workflow. |
| Brief, Databases | **Remove** the placeholder routes. |
| Capabilities list | **Move** to Settings → Advanced, in plain words. |
| MCP | **Keep the implementation.** Settings → Integrations is renamed "Connected apps" with plain copy; tokens and external servers still work. |
| Milestone / "Coming in Mx" copy | **Remove** wherever it appears. |

## 3. Reused functionality

- Ask SSE pipeline (`ask/pipeline.py`), retrieval, reranking, graph fusion, prompt escaping,
  citation validation, injection screening, conversation persistence and history.
- Capture service (`services/capture.py`, idempotent) and the M9 captures endpoint.
- Agent runs (`POST /agent/runs`, route-task selection, idempotency keys), changesets, approve,
  reject and undo endpoints, `ChangesetReview` and `DiffView` components.
- Voice WebSocket session (`voice/session.py` already runs `run_ask` with the conversation id),
  `VoiceSessionController`, capture worklet and playback.
- Command palette content search; `/search`.
- Capabilities endpoint (`GET /workspaces/{id}/capabilities`).

## 4. Broken integrations and synchronization paths

1. **Grounded-only Ask.** With no usable evidence the pipeline returns the fixed
   `NO_INFORMATION_ANSWER` without calling the model, so "What is reinforcement learning?" is
   refused. With evidence, the system prompt forbids outside knowledge.
2. **Answers live on a different page from the input.** Home's composer pushes `/ask?q=`; the
   conversation then lives on `/ask`. Capture and Delegate results are shown in a transient
   status line on Home and never appear in a conversation.
3. **Actions are not in conversation history.** Captures and tasks started from a conversation
   are not recorded there, so a follow-up ("now summarise that page") has no context and the
   user cannot find what happened.
4. **"Save this as a page"** has no referent: the composer saves the literal words.
5. **Voice is a separate world.** `/talk` owns its own session UI; voice turns are persisted to a
   conversation, but the text thread never shows them unless the user navigates there.
6. **Stale lists.** Capture invalidates pages; a task's changeset approval must also refresh pages,
   the pending badge, the review list and the open page. Checked and fixed where missing.
7. **Local web build points at the hosted API** (`apps/web/.env.local`). Documented; local runs
   use `NEXT_PUBLIC_API_BASE_URL=http://localhost:8000` at build time.

## 5. Backend changes actually required

1. **Hybrid answering** (`ask/prompt.py`, `ask/pipeline.py`, `core/config.py`):
   - Setting `ASK_ANSWER_MODE=hybrid|grounded`, default `hybrid`. The answer-quality evaluation
     passes `grounded` explicitly so its abstention metrics keep their meaning.
   - No usable evidence: call the model with a constant general-assistant system prompt (no
     evidence block). It answers from general knowledge, must not claim to have found or read
     workspace content, and says so when the question is about the user's own notes.
   - Evidence present: a constant hybrid system prompt. The model cites evidence for workspace
     claims, may add general knowledge, and must keep the two apart; if the evidence is not
     relevant it ignores it and says the pages don't cover the question.
   - Metadata gains `answer_mode`: `workspace` (at least one validated citation) or `general`.
     `insufficient_evidence` keeps its meaning (no workspace evidence used), so Responsible AI
     counts and the evaluation stay valid. Prompt escaping, evidence screening and citation
     validation are unchanged; both new system prompts are constants.
2. **Action turns in conversations** (`services/conversations.py`, `api/v1/conversations.py`):
   `POST /workspaces/{id}/conversations/actions` records a user message and an assistant
   "action" message (`metadata.action = {type: capture|task, page_id|run_id, title}`) in a new
   or existing conversation. The server checks that the page or run exists in the workspace and
   writes the assistant text itself; the client only supplies ids and the user's words.
3. **Plain capability reasons** in the capabilities endpoint (no provider jargon in the
   user-visible `reason`; a separate `setup` hint for administrators).

No migrations, no new services, no new agent workflows.

## 6. Message routing (client, deterministic)

One send button. The composer classifies the message with documented rules, shows a small,
dismissible "Saving as a page / Starting a task" hint before sending when it isn't a question,
and the user can switch it with one click ("Just ask instead"). Defaults to conversation.

| Message | Route |
|---|---|
| Questions and anything else | Conversation (hybrid answer) |
| `save …`, `capture …`, `note: …`, `remember …`, `/save`; an attached file | Capture → page. "Save this (as a page)" with nothing else saves the last answer of the conversation |
| `update/add to/edit/rename/move/create/draft/write … page/note/doc`, `research … and prepare/write`, `/task` | Task → agent run with route-task's workflow; the previous answer is passed as quoted context when the message refers to "this/these/that/it" |

## 7. Acceptance criteria per journey

| # | Journey | Acceptance |
|---|---|---|
| 1 | New user opens Devasya | Lands on the chat; sees one composer, a greeting, starter prompts; sidebar shows Home, Conversations, Pages, Search only (plus Review badge when changes wait) |
| 2 | General question, empty workspace | A real answer streams; labelled "General answer · not from your pages"; no citations; no refusal |
| 3 | Capture | "Save: …" in the composer creates a page; the thread shows a "Saved as page" card with a link; the page appears in Pages and the sidebar tree without reload |
| 4 | Create and edit a page | From Pages: new page, type, title persists after reload |
| 5 | Workspace question | The answer uses the page content |
| 6 | Citation | The answer shows a source chip that links to the page |
| 7 | Question not in the workspace | Answered |
| 8 | No pretence | Labelled general; no source list; `answer_mode=general` |
| 9 | Ask to update a page | "Update the X page …" starts a task; the thread shows a task card with status |
| 10 | Review, approve, undo | The card shows the proposed diff with Approve/Reject; approving updates the page; Undo restores the previous text |
| 11 | Voice | The mic in the composer starts a session in the same conversation (when configured); turns appear in the thread; when not configured the mic explains what to set and does nothing else |
| 12 | Search | Captured text is found from Search and opens the page |

Journeys run in Playwright against the isolated e2e stack (mock auth, simulated LLM, real
Postgres/Redis/collab/worker), and separately by hand-run browser automation against the local
stack with the real configured LLM (Groq) for journeys 2, 5–8. Voice is tested with real local
providers only if they can be loaded locally; otherwise it is reported as not verified.

## 8. Phases

1. Backend: hybrid answering, action turns, capability copy; unit and integration tests.
2. Chat: merged Home/Ask surface, unified composer with routing, action and task cards with
   inline review, voice in the composer.
3. Shell: sidebar (Home, Conversations, Pages, Search, Review badge), conversations list page,
   redirects, removal of placeholders, settings regrouping, jargon pass, palette cleanup.
4. Sync: query invalidation across capture, task, changeset decisions and voice turns.
5. Validation: unit tests, `make check`, Playwright journeys, live journeys, screenshots, reports.
