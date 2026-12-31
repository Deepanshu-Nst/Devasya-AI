# Multi-agent orchestration (M6)

Contract: [m6-m8-integration-contract.md](m6-m8-integration-contract.md) section 2.
Decision record: [ADR 0011](../decisions/0011-supervisor-multi-agent-on-langgraph.md).
Single-agent runtime it builds on: [agent-runtime.md](agent-runtime.md).

Code: `apps/api/src/devasya_api/agents/multi/` (`graph.py` supervisor graph, `messages.py`
typed messages, `specs.py` agents, `dag.py` scheduling, `workflows.py` templates,
`verification.py`, `prompts.py`). Tests: `tests/unit/test_agent_multi.py`,
`tests/integration/test_agent_multi_workflows.py`, `tests/integration/test_agent_multi_runtime.py`.

## Workflows

`agent_runs.workflow` is set at creation (`AgentRunCreate.workflow`, default `delegate`)
and never changes. `delegate` runs the M4 graph unchanged (voice and MCP use it). The other
four run the supervisor graph:

| Workflow       | Supervisor plan                                                                                                                                                                         | Then                                                     |
| -------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------- |
| `research`     | `research` (research agent) -> `knowledge` (knowledge agent)                                                                                                                            | verification, cited answer                               |
| `plan_execute` | `plan` (planning agent); its `TaskPlan` is expanded into `x-<task>` execution subtasks with the plan's dependencies                                                                     | verification, changeset preview, approval                |
| `maintenance`  | `maintain` (knowledge agent, `inputs.page_id` = `context.page_id`): reads the page, uses `graph_search` / `graph_neighbors` when registered, proposes Living Page updates as changesets | verification, approval                                   |
| `complex`      | supervisor LLM -> `SupervisorPlan` (typed subtasks with `depends_on`)                                                                                                                   | parallel delegation, aggregation, verification, approval |

`page_id` is required for `maintenance` (422 otherwise), must be a page of the workspace the
caller can read (404 otherwise) and is stored as `agent_runs.context = {"page_id": ...}`.

## Graph

```
START -> resolve_scope -> supervise -> dispatch --Send x N--> run_subtask --+
                                         ^  |                               |
                                         |  +-------------------------------+ (next wave)
                                         |  |
                                         |  +-> draft -> verify --revise--> draft (<= rounds)
                                         |                 |
                                         |                 +-> approval_request -> approval_wait
                                         |                       (interrupt while changesets pending)
                                         |                                  -> finalize -> END
```

| Node            | Does                                                                                                                                                                                                                                                             |
| --------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `resolve_scope` | current role; `registry.available("agent", role)` (same as M4)                                                                                                                                                                                                   |
| `supervise`     | fixed template or supervisor LLM (`json_call` with one repair; the check validates the DAG); inserts `agent_subtasks` rows; event `supervisor.plan`                                                                                                              |
| `dispatch`      | folds the finished wave (status, typed output with global evidence labels, changesets), expands a planning subtask, skips dependents of failed subtasks, routes at most `MULTI_AGENT_MAX_PARALLEL` ready subtasks; events `route`, `subtask.completed` (skipped) |
| `run_subtask`   | one worker agent on one subtask (below); events `subtask.started`, `tool.*`, `changeset.proposed`, `subtask.completed`                                                                                                                                           |
| `draft`         | aggregator LLM: answer from the typed outputs and the evidence (labels `S#`)                                                                                                                                                                                     |
| `verify`        | deterministic verification (below); events `verification.completed`, `route` on revise                                                                                                                                                                           |
| `approval_*`    | the M4 approval nodes: `approval.waiting`, `interrupt()`, `approval.resolved`                                                                                                                                                                                    |
| `finalize`      | answer + footer (subtask counts and failures, verification verdict, proposals with decisions, inferred-facts note, no-evidence note); event `summary`                                                                                                            |

Every node runs through the same wrapper as the M4 graph: identity guard (the checkpoint's
`run_id`/`user_id` must equal the claimed run), lease and cancel checks, deadline, a span
`agent.node.<name>`, and `progress(plan, usage)`. The graph is compiled per run by
`AgentRuntime` and invoked with the same `AsyncPostgresSaver` and `durability="sync"`.

## Agents

| Agent        | Tools (intersected with the role's tools)                                                                                                                   | Output               | Iterations / tool calls |
| ------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------- | ----------------------- |
| supervisor   | none                                                                                                                                                        | `SupervisorPlan`     | 1 LLM call (+1 repair)  |
| research     | `search_workspace`, `get_page`, `get_page_blocks`, `get_citations`, `graph_search`, enabled external read tools                                             | `ResearchFindings`   | 5 / 4                   |
| knowledge    | `search_workspace`, `list_pages`, `get_page`, `get_page_blocks`, `graph_search`, `graph_neighbors`, `append_to_page`, `prepare_page_changes`, `create_page` | `KnowledgeReport`    | 6 / 5                   |
| planning     | `search_workspace`, `graph_search`                                                                                                                          | `TaskPlan`           | 3 / 2                   |
| execution    | every role tool except external writes                                                                                                                      | `ExecutionReport`    | 4 / 3                   |
| verification | `get_citations` + deterministic checks                                                                                                                      | `VerificationReport` | no LLM                  |

A worker agent loops over typed actions: `{"action": "tool", "tool", "arguments"}` or
`{"action": "finish", "output"}`. The output is validated against the agent's model (one
repair attempt; a `TaskPlan` is also checked as a DAG). Fields that record what happened
(`KnowledgeReport.proposed_changesets`, `ExecutionReport.steps` / `changeset_ids`) are
filled by the runtime from real tool results; model-written values are ignored. Evidence
labels a model cites that no tool returned are removed and reported to verification.
Inferred facts lose their evidence labels (they are never citations).

A tool name that is not offered to the agent is not invoked: the agent gets a
`tool_not_permitted` observation and a `security_events` row (`tool_denied`) is recorded.
Everything else goes through `ToolRegistry.invoke(origin="agent")`, which checks the
current role again. Write tools only create changesets. Graph tools that are not registered
are simply not offered.

Agents never talk to each other in free text: a subtask receives the typed outputs of its
dependencies as `<untrusted_data source="subtask:<key>">` sections.

## State

`MultiState` (checkpointed, JSON only): identity, `role`, `tools`, `subtasks`
(`key -> {agent, title, depends_on, inputs, status, attempts, error_code}`), `order`
(topological), `results` (reducer: merge, written by parallel branches), `outputs`,
`evidence` (global `S#` labels, assigned when a wave is folded), `fact_problems`,
`changeset_ids`, `changesets`, `draft`, `draft_round`, `feedback`, `verification`,
`final_text`, `cited`, `decided`, `usage` (reducer: element-wise max, since parallel
branches charge one shared `Meter`), `plan` (PlanStep view: `"<agent>: <title>"`).

## Budgets and limits

- Run limits are the M4 `RunLimits` copied at creation (`AGENT_MAX_*`): a step is charged per
  tool-using agent iteration, every LLM request (supervisor, agents, aggregator, repairs,
  retries) and tool call is charged to the one `Meter`, the deadline applies to the run.
- `MULTI_AGENT_MAX_SUBTASKS` bounds the supervisor plan and the plan after expansion;
  `MULTI_AGENT_MAX_PARALLEL` the size of a wave; `MULTI_AGENT_SUBTASK_TIMEOUT_SECONDS` one
  subtask attempt; `MULTI_AGENT_MAX_VERIFICATION_ROUNDS` the revise loop.
- Per-agent iteration and tool-call budgets (table above).

## Failure behaviour

| Failure                                                                                           | Result                                                                                                                        |
| ------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------- |
| invalid supervisor plan (schema, cycle, unknown dependency, too many)                             | one repair, then run `failed` / `llm_invalid_output`                                                                          |
| subtask attempt fails (LLM error, invalid output after repair, iteration or tool budget, timeout) | one retry with backoff; then subtask `failed`, dependents `skipped` (`dependency_failed`), the run continues                  |
| no subtask succeeded                                                                              | run `failed` / `subtasks_failed` (retryable): a user retry resets failed and skipped subtasks and resumes from the checkpoint |
| run limit (`limit_*`), cancellation, lease loss                                                   | as M4 (run ends; subtasks still pending/running become `cancelled` / `failed`)                                                |
| tool failure                                                                                      | an observation for the agent; retryable failures of idempotent tools are retried by the runtime (M4 rules)                    |
| aggregator LLM fails                                                                              | the run completes with a system footer and no cited narrative                                                                 |

Crash recovery is the M4 mechanism: the sweeper re-enqueues an expired lease and
`ainvoke(None)` continues from the checkpoint. Writes of branches that finished in an
interrupted wave are kept by the checkpointer; only in-flight branches re-run (a re-run
proposal is reused through its idempotency key `{run_id}:{subtask}:{iteration}`).

## Verification

`verification.verify_draft` (deterministic, `safety.grounding.check_claims`, lexical or NLI
per `SAFETY_CLAIM_CHECKER`):

- labels not in the evidence -> `fabricated citation S#`;
- cited blocks `get_citations` no longer returns -> `unavailable source S#`;
- a sentence that cites evidence and is not supported -> unsupported claim;
- fact labels removed earlier -> `unknown evidence label S# in subtask <key>`.

`pass` without draft problems; `revise` (draft again with the problems as feedback) while
rounds remain; else `fail`: unsupported sentences are removed from the final answer, invalid
labels are removed (`ask.citations.validate_citations`), and a `security_events` row
(`unsupported_claim`, low) is recorded. Confidence is the supported share of cited claims
(times 0.8 with citation problems, at most 0.5 without evidence): a signal, not a proof.
Uncited sentences are not scored.

## Safety

Every tool observation is screened with `safety.screen`; flagged text records a
`security_events` row (`prompt_injection`, source `agent`, details: agent, subtask, tool,
categories, score, span count, action; never content) and is passed through
`safety.neutralize(action=SAFETY_INJECTION_ACTION)` before `wrap_untrusted`. Evidence
excerpts shown to a model are screened the same way. Security events are written by the
worker role through `safety.events.record_security_event` (`RunStore.record_security_event`);
a failure to record never ends a run.

## Persistence and trace

- `agent_subtasks` (worker role, fenced by the run lease): inserted at plan time (one
  transaction per row so `created_at` keeps plan order, `ON CONFLICT DO NOTHING`), started
  (`attempts + 1`), finished with the sanitized typed output (at most 60 KB stored). The
  `verification` row holds the `VerificationReport`.
- API: `AgentRun.workflow`, `AgentRun.context`; `AgentRunDetail.subtasks`
  (`AgentSubtaskView`), visible to the run's user only (RLS).
- Events: `supervisor.plan {workflow, source, revision, subtasks}`,
  `subtask.started {key, agent, attempt}`, `subtask.completed {key, agent, status, outcome}`
  (`status` `retrying` between attempts), `verification.completed {verdict,
unsupported_claims, citation_problems, confidence, round}`, `route {from, to, reason}`;
  `tool.started` / `tool.completed` / `changeset.proposed` carry `subtask`.
- Spans: `agent.node.<name>`, `agent.subtask`, `agent.tool`, `agent.tool.denied`,
  `agent.approval.wait` (ids, counts, codes; no content).

## Evaluation

`make agent-workflows-evaluate` (scratch DB): 17 synthetic tasks in
`ml/evaluation/datasets/agent-tasks/agent-workflows-v1.jsonl` through the supervisor graph
and through `delegate` as the baseline, with a scripted LLM and fake tools. Report kind
`agent_workflows` in `ml/evaluation/reports/`. It measures orchestration mechanics (routing,
dependency order, planning structure, verification of seeded problems, permissions,
recovery, cost, latency), not model quality. `LIVE=1` uses the configured provider.

## Known limitations

- A wave waits for its slowest branch before the next wave starts.
- A subtask killed mid-way re-runs in full (its read tools run again).
- Verification is lexical by default; it cannot judge uncited sentences or paraphrases well.
- Live-model behaviour (plan quality, tool choice) is not evaluated here.
