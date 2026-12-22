# M4 + M5 integration contract

Shared contract between `apps/web`, `apps/api`, `apps/collab` and `ml` for M4 (agents,
changesets, MCP) and M5 (voice). It extends [m3-integration-contract.md](m3-integration-contract.md);
everything there still holds. If a section must change, change it here first (coordinator).

Schema: migration `0006_agents_mcp_voice` (head). ORM: `devasya_api.db.models.{agent,mcp,voice}`.
Settings: `devasya_api.core.config.Settings` (M4/M5 blocks). Tool registry:
`devasya_api.tools.registry`.

## 0. Processes, roles, invariants

| Process                      | Command           | DB roles                                                                                  |
| ---------------------------- | ----------------- | ----------------------------------------------------------------------------------------- |
| API (+ MCP server, voice WS) | `make dev-api`    | `devasya_app` (RLS, `app.user_id` = verified caller)                                      |
| Outbox/indexing worker       | `make dev-worker` | `devasya_worker`                                                                          |
| Agent worker (ARQ)           | `make dev-agent`  | lifecycle + checkpoints: `devasya_worker`; every tool call: `devasya_app` as the run user |
| Collab (+ document service)  | `make dev-collab` | `devasya_collab`                                                                          |

- No new microservice: the agent worker is the same `devasya_api` package with its own ARQ
  `WorkerSettings` (`devasya_api.workers.agent_settings.AgentWorkerSettings`, queue
  `AGENT_QUEUE_NAME`).
- AI output is a proposal. Workspace content changes only when a user approves a changeset,
  and document content changes only through the collab document service (section 3), which
  keeps Yjs canonical and runs the normal store → projection → outbox → indexing path.
- Tools run with the initiating user's identity and current role. There is no SQL, shell,
  file-system or environment tool. Administrative operations are never agent/MCP/voice tools.
- Tool output, MCP descriptions/results, retrieved text and transcripts are untrusted data.
  They are placed in prompts inside delimited data sections and never treated as instructions.
- Never logged or sent to telemetry: audio, tokens (Supabase, MCP, tickets), MCP credentials,
  API keys, full prompts, document text. Use ids, counts, durations, error classes.

## 1. Agent runs

```
AgentRunStatus = queued | planning | running | waiting_approval | completed | failed | cancelled
PlanStep  { index, title (≤200), tool: str|null, status: pending|running|done|failed|skipped }
AgentRun  { id, workspace_id, conversation_id|null, source: web|voice|mcp, request, status,
            current_step|null, plan: PlanStep[], summary|null,
            result: { citations: Citation[], changeset_ids: uuid[], answer?: str },
            usage: { steps, tool_calls, llm_calls, prompt_tokens, completion_tokens, external_calls },
            limits: { max_steps, max_tool_calls, timeout_seconds, ... }, error_code|null,
            created_at, updated_at, started_at|null, completed_at|null }
AgentRunEvent { seq, type, payload, created_at }
```

`Citation` is the M3 citation shape (ref, page_id, block_id, source_block_id, page_title,
heading_path, excerpt, route, available).

| Method & path                                             | Body                                                                               | Response                                                                                              |
| --------------------------------------------------------- | ---------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------- |
| `POST /workspaces/{ws}/agent/runs`                        | `{ request: 1..4000, conversation_id?, idempotency_key?: [A-Za-z0-9._:-]{8,128} }` | 202 `AgentRun`; same key again → 200 the existing run                                                 |
| `GET /workspaces/{ws}/agent/runs`                         | `?limit=1..100 (30)&cursor=`                                                       | 200 `Paginated<AgentRun>` newest first                                                                |
| `GET /workspaces/{ws}/agent/runs/{id}`                    |                                                                                    | 200 `{ run, events: AgentRunEvent[] (≤500), tool_calls: ToolCall[], changesets: ChangesetSummary[] }` |
| `GET /workspaces/{ws}/agent/runs/{id}/events?after_seq=0` | `Accept: text/event-stream` → SSE (`event: <type>`, `id: <seq>`); else JSON list   | streams until a terminal status                                                                       |
| `POST /workspaces/{ws}/agent/runs/{id}/cancel`            |                                                                                    | 202 `AgentRun` (terminal runs: 409 `run_finished`)                                                    |
| `POST /workspaces/{ws}/agent/runs/{id}/retry`             |                                                                                    | 202 `AgentRun` (only `failed`; resumes from the last checkpoint)                                      |

`ToolCall { id, tool_name, origin, permission, status, error_code, duration_ms, changeset_id, created_at }`
(arguments are never returned verbatim).

Errors: non-member / another user's run → 404; agent disabled or LLM not configured → 503
`agent_not_configured`; `AGENT_RATE_LIMIT_PER_MINUTE` → 429 `rate_limited`; more than
`AGENT_MAX_ACTIVE_RUNS_PER_USER` active → 429 `too_many_active_runs`. Viewers may run agents
(read tools only); write tools fail with `forbidden` for them.

Event types (payloads: identifiers, titles, counts and short sanitized messages only):
`status {status, step?}`, `plan {steps: PlanStep[]}`, `step.started {index, title}`,
`step.completed {index, outcome}`, `tool.started {call_id, tool, permission}`,
`tool.completed {call_id, tool, ok, error_code?, duration_ms, changeset_id?}`,
`changeset.proposed {changeset_id, operation_type, page_id, summary}`,
`approval.waiting {changeset_ids}`, `approval.resolved {changeset_id, status}`,
`summary {text}`, `error {code, message, retryable}`, `cancelled {}`, `limit.reached {limit}`.

Durability: the graph uses LangGraph `AsyncPostgresSaver` on schema `agent_checkpoint`
(thread id = `agent_runs.thread_id` = run id). The worker claims a run with a lease
(`lease_owner`, `lease_expires_at`, renewed every `AGENT_LEASE_SECONDS/3`); a sweeper
re-claims `queued/planning/running` runs whose lease expired (worker crash) and resumes from
the last checkpoint. Enqueue uses ARQ job id `agent:{run_id}:{attempts}` (duplicate delivery
is a no-op because the claim is a conditional UPDATE). A run is loaded only after the
ownership row says `thread_id` belongs to that run; a checkpoint is never looked up by a
client-supplied thread id. Approval: the graph interrupts (`langgraph.types.interrupt`) with
status `waiting_approval`; deciding the last pending changeset of a run sets
`resume_requested_at` and enqueues a resume job. Cancellation sets `cancel_requested_at`; the
worker checks it between nodes and inside long tool calls, then marks `cancelled` (proposed
changesets stay pending for the user to reject; nothing applied is undone automatically).
Limits from settings (`AGENT_MAX_*`, timeout → `failed` + `limit.reached`). No run stays
`running` after its lease expires and the sweeper has run.

## 2. Tool registry (`devasya_api.tools.registry`)

`ToolSpec{name, description, input_model, output_model, permission, handler, min_role,
timeout_seconds, idempotent, requires_approval, origins, mcp_scope}`. `ToolRegistry.invoke(ctx,
name, args) -> ToolResult` validates, authorizes (origin, MCP scope, current role), runs with
the timeout, validates output, and audits to `tool_invocations`. WRITE tools return
`ChangesetRef` and must require approval; ADMIN tools cannot be exposed.

Devasya tools (module `devasya_api.tools.workspace`, factory `build_workspace_tools() ->
list[ToolSpec]`; one implementation used by agent, MCP server and voice):

| Name                   | Permission | Min role | Input                                                                                            | Output                                                                                                                                                                                                        |
| ---------------------- | ---------- | -------- | ------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `search_workspace`     | read       | viewer   | `{query 1..500, top_k 1..20 (8), page_ids?: uuid[] ≤20}`                                         | `{results: [{ref, page_id, page_title, block_id, source_block_id, heading_path, excerpt, score, route}]}` (M3 retrieval, hybrid + rerank)                                                                     |
| `list_pages`           | read       | viewer   | `{parent_page_id?: uuid, limit 1..100 (50), cursor?}`                                            | `{pages: [{page_id, title, parent_page_id, has_children, updated_at}], next_cursor}`                                                                                                                          |
| `get_page`             | read       | viewer   | `{page_id}`                                                                                      | `{page_id, title, parent_page_id, archived, updated_at, block_count, text (≤ 20k chars, projection order)}`                                                                                                   |
| `get_page_blocks`      | read       | viewer   | `{page_id, limit 1..500 (200)}`                                                                  | `{page_id, revision, blocks: [{block_id: source_block_id, type, text, props, depth, parent_block_id, fingerprint}]}` (live doc snapshot from collab when available, else projection with `fingerprint: null`) |
| `get_citations`        | read       | viewer   | `{message_id}` or `{block_ids: uuid[] ≤20}`                                                      | `{citations: Citation[]}` (own conversations only)                                                                                                                                                            |
| `search_conversations` | read       | viewer   | `{query 1..200, limit ≤20}`                                                                      | `{conversations: [{conversation_id, title, updated_at, snippet}]}` (caller's own)                                                                                                                             |
| `summarize_material`   | read       | viewer   | `{sources: [{page_id, block_ids?}] ≤10, focus?: str ≤500}`                                       | `{summary, citations: Citation[]}` (LLM over retrieved text; refuses without evidence)                                                                                                                        |
| `create_page`          | write      | editor   | `{title 1..200, parent_page_id?, content_markdown ≤ 40k}`                                        | `ChangesetRef` (`create_page`)                                                                                                                                                                                |
| `prepare_page_changes` | write      | editor   | `{page_id, operations: DocOp[] (1..50), summary ≤500}` (DocOp from section 3, without `restore`) | `ChangesetRef` (`edit_page`)                                                                                                                                                                                  |
| `append_to_page`       | write      | editor   | `{page_id, content_markdown ≤ 40k, after_block_id?, summary?}`                                   | `ChangesetRef` (`edit_page`)                                                                                                                                                                                  |
| `rename_page`          | write      | editor   | `{page_id, title}`                                                                               | `ChangesetRef`                                                                                                                                                                                                |
| `move_page`            | write      | editor   | `{page_id, new_parent_page_id: uuid                                                              | null}`                                                                                                                                                                                                        | `ChangesetRef` |
| `archive_page`         | write      | editor   | `{page_id}`                                                                                      | `ChangesetRef`                                                                                                                                                                                                |
| `inspect_changeset`    | read       | viewer   | `{changeset_id}`                                                                                 | `ChangesetDetail` subset (status, summary, diff, conflict)                                                                                                                                                    |

Markdown subset for `content_markdown`: `#`/`##`/`###` headings, `- `/`* ` bullets,
`1. ` numbered, `- [ ]`/`- [x]` checklist, `> ` quote, fenced code (```lang), paragraphs.
Converted in Python (`devasya_api.documents.markdown`) to `BlockSpec[]`.

External MCP tools are wrapped as specs named `mcp:{connection_name}:{tool}` with permission
`external_read` (owner marked `read_only`) or `external_write` (`approval_required`, the
default for enabled tools); `disabled` tools are not registered (section 6).

## 3. Document mutation service (collab internal API)

Collab exposes, on its HTTP port, `POST /internal/v1/documents/snapshot` and
`POST /internal/v1/documents/apply`. Disabled (404) unless `COLLAB_INTERNAL_SECRET` (≥32
chars) is set. API side: `COLLAB_INTERNAL_URL`, `COLLAB_INTERNAL_SECRET` (same value).

Auth: `Authorization: Bearer <JWT HS256>` signed with the secret, claims `iss="devasya-api"`,
`aud="devasya-collab-internal"`, `sub=<user_id>`, `ws=<workspace_id>`, `page=<page_id>`,
`op="snapshot"|"apply"`, `body=<sha256 hex of the exact request body>`, `iat`, `exp ≤ iat+60`,
`jti`. Collab verifies signature/claims/body hash, rejects replayed `jti` within 120 s, and then
authorizes the user against the database itself (snapshot: any member; apply: owner/editor,
page not archived). Failures: 401 `unauthorized`, 403 `forbidden`, 404 `not_found` (non-member or
wrong workspace), 409 `page_archived` (apply only).

Body `{ workspace_id, page_id, user_id, ... }` must equal the claims.

```
BlockType = paragraph | heading | bulletListItem | numberedListItem | checkListItem | quote | codeBlock
BlockSpec = { id: string (BlockNote id, new uuid v4 for inserts), type: BlockType,
              props?: { level?: 1|2|3, checked?: boolean, language?: string },
              text: string (≤ 20000, plain), children?: BlockSpec[] (depth ≤ 3) }
Position  = { after_block_id: string } | { before_block_id: string } | { at: "start" | "end" }
DocOp     = { op: "insert_blocks", position: Position, blocks: BlockSpec[] (1..200) }
          | { op: "update_block", block_id, expected_fingerprint, block: { type?, props?, text } }
          | { op: "delete_block", block_id, expected_fingerprint }
          | { op: "restore", kind: "content", block_id, expected_content_fingerprint, data }
          | { op: "restore", kind: "subtree", block_id, after_block_id|before_block_id|parent_block_id, data }
            // collab-generated inverses only; the API stores and passes them back unchanged
```

- `fingerprint` = sha256 hex of a canonical serialization of a block subtree (type, props
  without defaults, normalized text, inline marks/links, child fingerprints). Computed only
  in collab; any change inside the subtree changes it.
- Snapshot request `{workspace_id, page_id, user_id}` → 200 `{ revision, blocks: [{ block_id,
type, text, props, depth, parent_block_id, fingerprint, rich: bool }] }` from the live
  document (loaded through Hocuspocus if not in memory).
- Apply request `{workspace_id, page_id, user_id, changeset_id, source_revision, operations}` →
  200 `{ status: "applied" | "already_applied" | "conflict", revision, inverse_operations?,
conflicts?: [{ index, block_id, reason: "missing"|"changed"|"anchor_missing"|"duplicate_id"|"invalid" }] }`.
  - All preconditions are checked against the live Y.Doc before any mutation; any failure →
    `conflict`, nothing applied. Blocks not referenced by the operations are never touched,
    so concurrent edits elsewhere in the page survive. A changed `revision` alone is not a
    conflict; a changed or missing target block is.
  - Mutation runs in one Yjs transaction through a Hocuspocus direct connection (live
    editors receive it), then the document is stored immediately (normal store path:
    version bump, projection, outbox). Response `revision` is the stored `page_documents.version`.
  - Idempotency: the Y.Doc map `devasya:changesets` records `changeset_id → {inverse}`;
    re-applying returns `already_applied` with the recorded inverse and the current stored version.
  - Preconditions are evaluated sequentially on a scratch copy: later operations see earlier
    ones. `update_block` with changed text drops inline marks of that block (kept when only
    type/props change); snapshot `rich: true` flags blocks where that would lose formatting.
  - `inverse_operations` restore the exact previous content of touched blocks (including
    formatting) and carry `expected_fingerprint`s of the applied state, so an undo conflicts
    instead of overwriting later edits to those blocks.

## 4. Changesets (`/api/v1`, bearer)

```
ChangesetStatus = draft | awaiting_approval | approved | rejected | applied | failed | reverted | conflicted
ChangesetSummary { id, workspace_id, page_id|null, page_title|null, agent_run_id|null, origin,
                   operation_type, status, summary, error_code|null, reverts_changeset_id|null,
                   reverted_by_changeset_id|null, created_at, approved_at, applied_at, reverted_at }
BlockView  { block_id, type, text, depth, props }
DiffEntry  { kind: added|removed|changed|unchanged, before?: BlockView, after?: BlockView }
ChangesetDetail = ChangesetSummary + { source_revision, resulting_revision, operations,
                   preview: { page_title, title_change?: {from,to}, move?: {from_parent, to_parent},
                              diff: DiffEntry[] }, conflict|null, events: [{event, detail, created_at}] }
```

| Method & path                                     | Response                                                                                                  |
| ------------------------------------------------- | --------------------------------------------------------------------------------------------------------- |
| `GET /workspaces/{ws}/changesets?status=&run_id=` | 200 `Paginated<ChangesetSummary>` (actor's own)                                                           |
| `GET /workspaces/{ws}/changesets/{id}`            | 200 `ChangesetDetail`                                                                                     |
| `POST /workspaces/{ws}/changesets/{id}/approve`   | 200 `ChangesetDetail` with status `applied`, `conflicted` or `failed` (approve = apply)                   |
| `POST /workspaces/{ws}/changesets/{id}/reject`    | 200 `ChangesetDetail` (`rejected`)                                                                        |
| `POST /workspaces/{ws}/changesets/{id}/undo`      | 201 `{ revert: ChangesetDetail, original: ChangesetDetail }`; conflict → 409 `undo_conflict` with details |

State machine (row locked `FOR UPDATE`): `awaiting_approval → approved → applied|failed|conflicted`,
`awaiting_approval → rejected`, `applied → reverted` (via a compensating changeset with
`operation_type="revert"`, `reverts_changeset_id`, created and applied by the undo request; the
user's undo click is its approval). Approve of `applied` → 200 unchanged (idempotent). Approve
of `rejected/reverted/conflicted` → 409 `invalid_state`. `failed` may be approved again (retry;
the collab marker makes it safe). Only the actor, with editor/owner role at that moment, may
decide. Every transition writes `changeset_events`. Document service unavailable → 503
`document_service_unavailable` and the changeset stays `approved` (retry allowed).
Page operations (create/rename/move/archive) run through `services.pages` in the API
transaction, with their normal outbox events; their inverses are archive/rename/move/restore.

## 5. Devasya MCP server

- Official Python SDK (`mcp` 2.3, `MCPServer` low-level tool handlers), Streamable HTTP
  mounted at `MCP_SERVER_PATH` (`/mcp`) in the API app; stateless HTTP mode with JSON
  responses allowed. Protocol versions: whatever the installed SDK negotiates (2025-11-25 via
  handshake, 2026-07-28 modern), documented from the SDK, not assumed.
- Auth: `Authorization: Bearer dvs_mcp_<random>`; personal workspace-scoped token resolved by
  `app_security.resolve_mcp_token(sha256(token))` → `{token_id, user_id, workspace_id, scopes,
role}` (still a member). Missing/invalid → HTTP 401 with `WWW-Authenticate: Bearer`.
  Supabase JWTs are not accepted on `/mcp`.
- Tools: registry specs with `mcp_server` in `origins` and the token's scope (`read` →
  read tools; `propose` → also write tools that return pending changesets). Names exposed:
  `search_workspace, list_pages, get_page, get_page_blocks, get_citations, create_page,
prepare_page_changes, inspect_changeset` (+ `append_to_page`, `rename_page`, `move_page`,
  `archive_page`). Tool results: structured content validated by the output model, plus a
  short text rendering. Errors → MCP tool error results (`isError: true`) with the code.
- Rate limit `MCP_RATE_LIMIT_PER_MINUTE` per token (Redis); audit: `tool_invocations`
  (`origin="mcp_server"`, `mcp_token_id`).
- Token management (`/api/v1`, Supabase bearer, own tokens):
  `GET/POST /workspaces/{ws}/mcp/tokens` (`POST {name, scopes: ["read"]|["read","propose"],
expires_in_days?}` → 201 `{token: McpTokenSummary, secret}`; the secret appears only once),
  `DELETE /workspaces/{ws}/mcp/tokens/{id}` (revoke).

## 6. MCP client (external servers)

- Owners manage connections: `GET/POST /workspaces/{ws}/mcp/connections`,
  `GET/PATCH/DELETE /workspaces/{ws}/mcp/connections/{id}`,
  `POST /workspaces/{ws}/mcp/connections/{id}/test` (connect, initialize, list tools, store
  discovered tools), `PATCH /workspaces/{ws}/mcp/connections/{id}/tools/{tool_id}`
  `{permission: disabled|read_only|approval_required}`,
  `GET /workspaces/{ws}/mcp/connections/{id}/invocations?limit=` (recent audit rows).
  Members can list connections/tools (no secrets). Non-owners → 403.
- `POST` body `{name, url, auth: {type: "none"} | {type: "bearer", token} | {type: "header",
header_name, value}}`. Secrets are encrypted with Fernet (`MCP_ENCRYPTION_KEYS`, first key
  encrypts, all decrypt) into `mcp_connection_secrets`; never returned, logged or traced.
  Without keys, authenticated connections → 503 `encryption_not_configured`.
- Transport: official SDK Streamable HTTP client only. No stdio for user-supplied servers.
- SSRF: https only (http only when `MCP_CLIENT_ALLOW_HTTP` in dev/test); every resolved
  address must be public (reject loopback, private, link-local incl. 169.254.169.254,
  CGNAT, multicast, reserved, unspecified, IPv6 ULA/link-local/mapped equivalents, and
  metadata hostnames) unless `host:port` is in `MCP_CLIENT_ALLOWED_PRIVATE_HOSTS` and
  `APP_ENV` is development/test. The connection is pinned to the validated IP (no DNS
  rebinding window); redirects are not followed; response size/time are bounded.
- Discovered tools are stored with `permission="disabled"`. Descriptions are truncated and
  treated as data. Inputs are validated against the stored JSON Schema (`jsonschema`,
  Draft 2020-12) before invocation; results
  are size-bounded, validated against `outputSchema` when present, and wrapped as untrusted.
  If the server's tool schema changes (`schema_hash`), the tool reverts to `disabled`.
- Agent use: `external_read` tools run directly; `external_write` tools create a changeset
  `operation_type="external_tool_call"` (`operations=[{tool, arguments}]`) and run once only
  after approval, never retried automatically.

## 7. Voice (M5)

- `GET /workspaces/{ws}/voice/config` → `{ available, asr: {provider, model, streaming_partials},
tts: {provider, voices: str[], sample_rate}, missing: str[] }` (no secrets).
- `POST /workspaces/{ws}/voice/sessions {mode: ask|delegate, conversation_id?}` → 201
  `{ session_id, ticket, ws_url, expires_at, audio_in: {encoding: "pcm_s16le", sample_rate: 16000,
channels: 1, frame_ms: 20}, audio_out: {encoding: "pcm_s16le", sample_rate, channels: 1} }`;
  503 `voice_not_configured` (ASR or TTS disabled); 429 `too_many_sessions`.
  Ticket: random 32 bytes, stored hashed in Redis for `VOICE_TICKET_TTL_SECONDS`, single use,
  bound to user + workspace + session.
- WebSocket `GET /api/v1/voice/ws`. First message within 5 s: `{"type":"auth","ticket"}`.
  Origin must be in `CORS_ALLOWED_ORIGINS`. Then:
  - client → server text: `config {hands_free, voice?, mode?}`, `mute`, `unmute`,
    `turn.submit {utterance_id, text, mode}`, `interrupt`, `cancel`,
    `approve {changeset_id, confirmation_id}`, `reject {changeset_id, confirmation_id}`,
    `ping`, `end`.
  - client → server binary: PCM16LE mono 16 kHz frames (≤ 64 KiB each, 20 ms recommended).
  - server → client text: `ready {session_id, audio_out}`, `vad {state: speech_start|speech_end}`,
    `transcript.partial {utterance_id, text}`, `transcript.final {utterance_id, text}`,
    `turn.started {turn_id, mode, utterance_id}`, `answer.delta {turn_id, text}`,
    `answer.done {turn_id, message_id, conversation_id, text, citations}`,
    `agent.run {turn_id, run_id, status}`, `agent.event {run_id, type, payload}`,
    `changeset.pending {changeset_id, summary, spoken_summary, confirmation_id}`,
    `changeset.decided {changeset_id, status}`, `tts.start {turn_id}`, `tts.end {turn_id}`,
    `turn.interrupted {turn_id, reason}`, `turn.done {turn_id}`,
    `error {code, message, retryable}`, `session.ended {reason}`, `pong`.
  - server → client binary: 12-byte header `"DV"`, u8 version=1, u8 kind=1 (tts pcm),
    u32 BE turn_id, u32 BE seq, then PCM16LE mono at `audio_out.sample_rate`. The client
    drops audio whose turn_id is not the current turn.
- Turn rules: partial transcripts are display-only. One final transcript → at most one
  `turn.submit` → one Ask or Delegate request. Barge-in (server VAD speech start ≥
  `VOICE_BARGE_IN_MIN_SPEECH_MS` while speaking/thinking, or `interrupt`) cancels the turn's
  LLM stream and TTS, sends `turn.interrupted`; the client stops playback and flushes its queue
  at once. Delegate runs already created continue (durable) unless the user says/clicks cancel;
  nothing committed is reversed.
- Approval by voice: `changeset.pending` is sent only for a changeset that was displayed and
  summarized; `confirmation_id` is single use and bound to (session, changeset). A spoken
  affirmative (deterministic phrase match, not the LLM) approves only that changeset;
  anything ambiguous re-asks. Approval goes through the same changeset service.
- Transcripts are persisted as conversation messages (`metadata.source="voice"`). Raw audio
  is never stored or logged. Sessions end (and providers are closed) on `end`, socket close,
  ticket/JWT expiry, `VOICE_SESSION_TIMEOUT_SECONDS`, `VOICE_IDLE_TIMEOUT_SECONDS`, sign-out
  and workspace switch (client closes the socket).

## 8. Telemetry

Spans (attributes are ids, counts, durations, codes): `agent.run`, `agent.node.<name>`,
`agent.tool <tool>`, `agent.approval.wait`, `changeset.apply`, `mcp.server.call`,
`mcp.client.connect`, `mcp.client.call`, `voice.session`, `voice.turn`, `voice.asr`,
`voice.tts`; metrics as span attributes: `asr.first_partial_ms`, `asr.endpoint_ms`,
`llm.ttft_ms`, `tts.first_audio_ms`, `barge_in.stop_ms`, `turn.total_ms`.
