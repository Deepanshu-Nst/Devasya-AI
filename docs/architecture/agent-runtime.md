# Agent runtime (M4)

Contract: [m4-m5-integration-contract.md](m4-m5-integration-contract.md) section 1.
Decision record: [ADR 0007](../decisions/0007-langgraph-agent-runtime.md).

## Processes

- API (`devasya_app`): `create_run`, list/get/events/cancel/retry. Never loads checkpoints.
- Agent worker (`make dev-agent`, `AgentWorkerSettings`, queue `AGENT_QUEUE_NAME`):
  lifecycle and checkpoints as `devasya_worker`; every tool call as the run user through
  `devasya_app` (a transaction with `app.user_id` set, so RLS applies).

## Graphs

`agent_runs.workflow` selects the graph (M6). `delegate` (the default, used by voice and MCP)
is the single-agent graph below. `research`, `plan_execute`, `maintenance` and `complex` run
the supervisor graph: a supervisor decomposes the request into typed subtasks for worker
agents (research, knowledge, planning, execution), runs independent subtasks in parallel,
verifies the aggregated answer and reuses the approval nodes below. Lease, checkpoints,
limits, cancellation and the node wrapper are shared. See
[multi-agent-orchestration.md](multi-agent-orchestration.md) and
[ADR 0011](../decisions/0011-supervisor-multi-agent-on-langgraph.md).

### Single-agent graph (`delegate`)

| Node                                 | Does                                                                                                                                                   |
| ------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `resolve_scope`                      | current role of the user, list of tools `registry.available("agent", role)`                                                                            |
| `plan`                               | LLM -> `{steps:[{title, tool                                                                                                                           | null}]}`(at most`AGENT_MAX_STEPS`, only listed tools) |
| `select_tool`                        | LLM -> `{tool, arguments}` for the current step (a step is charged here)                                                                               |
| `execute`                            | `ToolRegistry.invoke(ToolContext(origin="agent", run_id, idempotency_key=f"{run_id}:{step}:{n}"))`, retries retryable failures of idempotent tools     |
| `validate`                           | step done/failed; `invalid_arguments` sends the step back to `select_tool` (at most twice)                                                             |
| `approval_request` / `approval_wait` | emits `approval.waiting`; `interrupt()` while changesets are `draft/awaiting_approval/approved`                                                        |
| `summarize`                          | LLM report; citations are validated against retrieved evidence only; deterministic footer lists steps, proposals and states when no evidence was found |

Evidence comes from tool outputs (`results` / `citations` lists). Labels `S1..` are assigned
by the runtime. A summary that cites an unknown label has it removed (M3 citation validator).
If the LLM budget is spent at the last step the report falls back to a system-generated
outline and the run still completes.

## Run lifecycle

`queued -> planning -> running -> (waiting_approval -> running)* -> completed | failed | cancelled`

- Claim: conditional `UPDATE` setting `lease_owner`, `lease_expires_at`, `attempts+1`.
  Claimable: `queued` without live lease; `planning/running` with an expired lease;
  `waiting_approval` with `resume_requested_at`, `cancel_requested_at`, or no pending
  changesets (within `AGENT_APPROVAL_TTL_HOURS`); `failed` with `resume_requested_at` (retry).
- Monitor task per run: every `AGENT_LEASE_SECONDS/3` renews the lease; every second reads
  `cancel_requested_at`/`deadline_at`/`lease_owner` and cancels the graph task (this is how
  cancellation reaches a running tool). Nodes also check before they start.
- Terminal events are appended before the status flips, so an SSE reader that sees a terminal
  status has all events.
- Sweeper (every `lease/3`, 2 to 15 s): re-enqueue claimable runs; runs claimed
  10 times without finishing become `failed` / `worker_crashed`.
- Shutdown (SIGTERM) expires the lease at once so another worker can resume.

## Events

`agent_run_events.seq` is `max+1` per run (unique constraint, retry on conflict). Payloads are
sanitized (strings cut to 300 chars, secrets scrubbed). The SSE endpoint polls by `seq`
(`id:` = seq, `Last-Event-ID` and `after_seq` resume), sends `: heartbeat`, and ends after a
terminal status. Without `Accept: text/event-stream` it returns a JSON list.

## Limits (`agent_runs.limits` copies the settings at creation)

`AGENT_MAX_STEPS`, `_MAX_TOOL_CALLS`, `_MAX_LLM_CALLS`, `_TOKEN_BUDGET` (provider usage, or
chars/4 when absent), `_MAX_EXTERNAL_CALLS`, `_TIMEOUT_SECONDS` (`deadline_at`),
`_MAX_RETRIES`. Reaching one emits `limit.reached {limit}` + `error`, status `failed`,
`error_code` `limit_<name>` (`limit_timeout` for the deadline). Retrying a failed run
resets the budget window and extends the deadline.

## API errors

404 non-member / other user's run; 503 `agent_not_configured` (disabled or no LLM);
429 `rate_limited` (`AGENT_RATE_LIMIT_PER_MINUTE`, Redis fixed window) and
`too_many_active_runs`; 409 `run_finished` (cancel), `run_not_failed` (retry).
`devasya_api.agents.service.create_run(api, ..., source="voice")` is the entry point for voice.

## Observability

Spans `agent.run`, `agent.node.<name>`, `agent.tool`, `agent.approval.wait` with ids, counts,
durations, codes. No prompts, tool arguments/outputs, request text or credentials
(`agents/telemetry.py`; tested in `test_agent_telemetry.py`).

## Tests

`make test-agents`: unit (limits, LLM protocol, prompts, evidence, schema pin, telemetry,
multi-agent DAG/routing/verification) and integration (runtime, API, telemetry, SIGKILL
restart, multi-agent workflows and runtime). LLM and tools in tests are labelled
deterministic fakes. `make agent-evaluate` runs 26 scripted tasks on a scratch database
(`LIVE=1` uses the configured provider and spends quota; not run in CI).
`make agent-workflows-evaluate` runs the M6 workflow tasks against the `delegate` baseline.

## Open items

- Checkpoint rows of finished runs are not pruned.
- A node killed mid-way is re-run in full: a read tool executes again; a proposal is reused
  through its idempotency key.
- `AGENT_TEST_PLUGIN` (APP_ENV=test only) lets the restart test inject scripted fakes into
  the real worker.
