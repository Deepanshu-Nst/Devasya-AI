# ADR 0011: Supervisor multi-agent workflows on the existing LangGraph runtime

Status: accepted (M6)

## Context

M6 adds workflows that need more than one plan/act loop: research with a relating step,
planning followed by execution in dependency order, page maintenance, and open-ended
requests decomposed into parallel subtasks. ADR 0007 chose one graph with no agent
hierarchy. The new workflows must keep every M4 guarantee (lease, checkpoints, budgets,
cancellation, registry authorization, changeset approval) and must not add a queue, a
service or a database.

## Decision

1. **One supervisor `StateGraph` per run, compiled by the same `AgentRuntime`.** The run's
   `workflow` selects the graph; `delegate` keeps the M4 graph unchanged. Same checkpointer
   (`durability="sync"`), lease, `Meter`, deadline, cancellation and node wrapper.
2. **Typed subtasks, not agent chat.** The supervisor produces a `SupervisorPlan` (fixed
   templates for `research`, `plan_execute`, `maintenance`; the LLM for `complex`),
   validated as a DAG (no cycles or unknown dependencies, at most
   `MULTI_AGENT_MAX_SUBTASKS`). Worker agents return pydantic models; dependents receive
   them as untrusted data. Runtime-owned fields (steps, changeset ids) come from real tool
   results.
3. **Waves with LangGraph `Send`.** `dispatch` sends up to `MULTI_AGENT_MAX_PARALLEL` ready
   subtasks to `run_subtask` in one superstep; branch results merge through reducers
   (`results`: merge, `usage`: max because branches share one meter). Finished branches of
   an interrupted wave are kept by the checkpointer.
4. **Permitted tools = agent list ∩ role tools.** Tools not offered are never invoked
   (denial recorded as a security event); all calls go through `ToolRegistry.invoke`;
   writes are changesets behind the M4 `interrupt` approval.
5. **Deterministic verification before the answer.** Citation labels, block availability
   and claim support (`safety.grounding`) are checked; at most
   `MULTI_AGENT_MAX_VERIFICATION_ROUNDS` revisions; unsupported sentences are removed on
   `fail`.
6. **Persisted trace.** `agent_subtasks` rows (worker role, lease-fenced) and new run events
   (`supervisor.plan`, `subtask.*`, `verification.completed`, `route`).

## Alternatives considered

- _Nested sub-graphs per agent_: separate checkpoint namespaces and interrupt plumbing for
  little gain; the agent loop is small enough to run inside one node with its own budget.
- _Free-form agent conversation (group chat)_: unbounded cost and no typed contract between
  steps; hard to verify or replay.
- _A task queue per subtask (ARQ jobs)_: more moving parts, a second lease protocol, and
  approval/cancellation would span jobs.
- _LLM verification_: costs calls and is itself unverified; deterministic checks first, the
  NLI checker when configured.

## Consequences

- A wave waits for its slowest branch; a subtask killed mid-way re-runs in full (proposals
  are reused through idempotency keys `{run_id}:{subtask}:{iteration}`).
- Run budgets are shared by all agents of a run; long plans hit `AGENT_MAX_*` sooner than a
  single-agent run.
- The scripted evaluation measures orchestration mechanics only; model quality needs live
  runs.
