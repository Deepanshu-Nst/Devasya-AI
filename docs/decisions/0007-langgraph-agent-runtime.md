# ADR 0007: LangGraph agent runtime with durable, leased runs

Status: accepted (M4)

## Context

The agent must run for seconds to minutes, call tools as the initiating user, stop for a
human decision, survive a worker crash without repeating finished work, and never write
workspace content itself. Progress shown to users must be real.

## Decision

1. **One orchestration graph on LangGraph, no agent hierarchy.**
   `resolve_scope -> plan -> (select_tool -> execute -> validate)* -> approval -> summarize`.
   A single graph is enough for plan/act/validate and keeps the failure modes enumerable.
2. **Checkpoints on `AsyncPostgresSaver`, schema `agent_checkpoint`, `durability="sync"`.**
   Each node's output is stored before the next node starts. The tables come from migration
   0006 (a static copy of the saver's migrations); the worker never calls `setup()` and
   verifies at startup that the saver's migration count equals the recorded one (pinned by
   a test against the migration file). The connection uses the `devasya_worker`
   credentials and `search_path=agent_checkpoint`.
3. **Run lifecycle in `agent_runs`, not in the queue.** A worker claims a run with one
   conditional `UPDATE` (lease owner + expiry), renews the lease every `lease/3`, and every
   later write is fenced by `lease_owner`. ARQ is only a trigger: job id
   `agent:{run_id}:{attempts}`; a duplicate or stale job fails the claim and does nothing.
   A sweeper in the worker re-enqueues runs whose lease expired, runs still `queued` after
   a Redis outage, missed approval resumes and requested retries.
4. **Approval is `interrupt()` plus a database condition.** The graph stops at
   `approval_wait`; the run becomes `waiting_approval` and releases its lease. Deciding the
   last pending changeset sets `resume_requested_at` and calls `on_run_decided`. The node
   re-reads changeset statuses, so a missed hook is repaired by the sweeper.
5. **Strict JSON protocol, one repair.** Planner, tool selector and summarizer return one
   JSON object validated by pydantic; an invalid reply is repaired once, then the run fails
   with `llm_invalid_output`. Prompts list only `registry.available("agent", role)` tools.
   Workspace text and tool output go into `<untrusted_data>` sections that cannot close
   themselves.
6. **Limits are enforced in one `Meter`** (steps, tool calls, LLM calls, tokens, external
   calls, deadline). Retries (LLM and tool) use exponential backoff with jitter, only for
   retryable errors and never for non-idempotent tools. A user retry of a failed run starts
   a new budget window and deadline and continues from the last checkpoint.
7. **Ownership.** The thread id comes from the claimed run row. The checkpointed state
   carries run and user ids, and every node refuses a state that does not match.

## Consequences

- A crash re-runs only the node in flight. Tool calls carry `{run_id}:{step}:{n}`, so a
  re-run proposal is reused by the registry instead of duplicated; a read tool simply runs
  again.
- Recovery after a SIGKILL takes up to one lease (`AGENT_LEASE_SECONDS`, min 10 s) plus a
  sweep interval.
- Checkpoint rows are not pruned yet (see agent-runtime.md, open items).
- Postgres is the source of truth; Redis loss delays runs but loses none.
