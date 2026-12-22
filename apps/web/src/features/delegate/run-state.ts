import type { AgentRun, PlanStep, RunStatus } from "@/lib/api/agents-schemas";
import { isTerminalStatus, runStatusSchema } from "@/lib/api/agents-schemas";

/** A persisted run event as sent by the API (REST list or SSE frame). */
export interface LiveEvent {
  seq: number;
  type: string;
  payload: Record<string, unknown>;
}

export interface ActivityLine {
  seq: number;
  tone: "info" | "success" | "warning" | "error";
  text: string;
  /** Technical detail (raw tool name, error code) for a tooltip. */
  detail?: string;
}

export interface RunProgress {
  status: RunStatus;
  plan: PlanStep[];
  error: { code: string; message: string; retryable: boolean } | null;
  limitReached: string | null;
  /** Ids from `approval.waiting` that no `approval.resolved` event has closed. */
  awaitingChangesetIds: string[];
  activity: ActivityLine[];
  /** Why steps failed, by plan index (tool error codes from the plan or events). */
  stepErrors: Record<number, string>;
}

/** Merge event lists by `seq` (duplicates dropped, ascending). */
export function mergeEvents(...lists: readonly (readonly LiveEvent[])[]): LiveEvent[] {
  const bySeq = new Map<number, LiveEvent>();
  for (const list of lists) for (const event of list) bySeq.set(event.seq, event);
  return [...bySeq.values()].sort((a, b) => a.seq - b.seq);
}

export function lastSeq(events: readonly LiveEvent[]): number {
  return events.reduce((max, event) => Math.max(max, event.seq), 0);
}

function str(value: unknown): string | null {
  return typeof value === "string" && value !== "" ? value : null;
}

function strList(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((v): v is string => typeof v === "string") : [];
}

const OK_OUTCOMES = new Set(["ok", "proposed", "no_tool"]);

/** Readable descriptions of agent tools: `done` for finished work, `doing` while running. */
const TOOL_LABELS: Record<string, { done: string; doing: string }> = {
  search_workspace: { done: "Searched the workspace", doing: "Searching the workspace" },
  list_pages: { done: "Listed pages", doing: "Listing pages" },
  get_page: { done: "Opened a page", doing: "Opening a page" },
  get_page_blocks: { done: "Read a page", doing: "Reading a page" },
  get_citations: { done: "Looked up sources", doing: "Looking up sources" },
  search_conversations: {
    done: "Searched past conversations",
    doing: "Searching past conversations",
  },
  summarize_material: { done: "Summarized material", doing: "Summarizing material" },
  inspect_changeset: { done: "Checked a proposed change", doing: "Checking a proposed change" },
  graph_search: { done: "Searched the knowledge graph", doing: "Searching the knowledge graph" },
  graph_neighbors: { done: "Explored related notes", doing: "Exploring related notes" },
  append_to_page: { done: "Proposed an addition", doing: "Proposing an addition" },
  prepare_page_changes: { done: "Prepared edits", doing: "Preparing edits" },
  create_page: { done: "Proposed a new page", doing: "Proposing a new page" },
  rename_page: { done: "Proposed a new title", doing: "Proposing a new title" },
  move_page: { done: "Proposed moving a page", doing: "Proposing to move a page" },
  archive_page: { done: "Proposed archiving a page", doing: "Proposing to archive a page" },
};

/** "Searched the workspace" for `search_workspace`; unknown tools keep a tidied name. */
export function toolLabel(tool: string, form: "done" | "doing" = "done"): string {
  const known = TOOL_LABELS[tool];
  if (known) return known[form];
  const words = tool.replace(/[_.-]+/g, " ").trim();
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : "Tool";
}

/** User-facing reasons for step/tool failure codes (mirrors the API's agents/outcome.py). */
const STEP_FAILURE_REASONS: Record<string, string> = {
  document_service_unavailable:
    "Devasya couldn't open your pages. An administrator needs to configure the document service (COLLAB_INTERNAL_SECRET).",
  page_not_found: "A page the task needed no longer exists.",
  not_found: "Something the task referred to could not be found.",
  forbidden: "You do not have permission to change that page.",
  invalid_arguments: "The agent could not prepare a valid change.",
  tool_timeout: "This step took too long and was stopped.",
  tool_unavailable: "A tool this step needed is not available.",
};

export function stepFailureReason(code: string | null | undefined): string {
  return (code && STEP_FAILURE_REASONS[code]) || "This step failed.";
}

export const STATUS_LABELS: Record<RunStatus, string> = {
  queued: "Queued",
  planning: "Planning",
  running: "Running",
  waiting_approval: "Waiting for your approval",
  completed: "Completed",
  failed: "Failed",
  cancelled: "Cancelled",
};

/** Plain-language line for an event, or null for events not worth listing. */
export function describeEvent(event: LiveEvent): ActivityLine | null {
  const { seq, type, payload } = event;
  switch (type) {
    case "status": {
      const status = runStatusSchema.safeParse(payload.status);
      return status.success
        ? { seq, tone: "info", text: `Status: ${STATUS_LABELS[status.data]}` }
        : null;
    }
    case "plan": {
      const steps = Array.isArray(payload.steps) ? payload.steps.length : 0;
      return { seq, tone: "info", text: `Plan ready (${steps} ${steps === 1 ? "step" : "steps"})` };
    }
    case "step.started":
      return { seq, tone: "info", text: `Started: ${str(payload.title) ?? "step"}` };
    case "step.completed": {
      const outcome = str(payload.outcome) ?? "ok";
      const ok = OK_OUTCOMES.has(outcome);
      return {
        seq,
        tone: ok ? "success" : "error",
        text: ok
          ? `Step ${Number(payload.index ?? 0) + 1} finished`
          : `Step ${Number(payload.index ?? 0) + 1} failed`,
        detail: ok ? undefined : outcome,
      };
    }
    case "tool.started": {
      const tool = str(payload.tool) ?? "tool";
      return { seq, tone: "info", text: `${toolLabel(tool, "doing")}…`, detail: tool };
    }
    case "tool.completed": {
      const ok = payload.ok === true;
      const tool = str(payload.tool) ?? "tool";
      const code = str(payload.error_code);
      return {
        seq,
        tone: ok ? "success" : "error",
        text: ok
          ? toolLabel(tool)
          : `${toolLabel(tool, "doing")} failed. ${stepFailureReason(code)}`,
        detail: code ? `${tool} (${code})` : tool,
      };
    }
    case "changeset.proposed":
      return {
        seq,
        tone: "warning",
        text: `Proposed a change: ${str(payload.summary) ?? str(payload.operation_type) ?? "changeset"}`,
      };
    case "approval.waiting":
      return { seq, tone: "warning", text: "Waiting for your approval" };
    case "approval.resolved":
      return {
        seq,
        tone: "info",
        text: `Proposal ${str(payload.status) ?? "decided"}`,
      };
    case "summary":
      return { seq, tone: "success", text: "Summary written" };
    case "error":
      return {
        seq,
        tone: "error",
        text: `Error: ${str(payload.message) ?? str(payload.code) ?? "failed"}`,
      };
    case "cancelled":
      return { seq, tone: "warning", text: "Run cancelled" };
    case "limit.reached":
      return { seq, tone: "error", text: `Limit reached: ${str(payload.limit) ?? "limit"}` };
    // M6 multi-agent workflows (m6-m8-integration-contract.md section 2).
    case "supervisor.plan": {
      const count = Array.isArray(payload.subtasks) ? payload.subtasks.length : null;
      return {
        seq,
        tone: "info",
        text:
          count === null
            ? "Supervisor made a plan"
            : `Supervisor planned ${count} ${count === 1 ? "subtask" : "subtasks"}`,
      };
    }
    case "subtask.started":
      return {
        seq,
        tone: "info",
        text: `${str(payload.agent) ?? "agent"} started ${str(payload.title) ?? str(payload.key) ?? "a subtask"}`,
      };
    case "subtask.completed": {
      const status = str(payload.status) ?? "done";
      const ok = status === "done" || status === "skipped";
      return {
        seq,
        tone: ok ? "success" : "error",
        text: `${str(payload.agent) ?? "agent"} ${ok ? "finished" : status} ${str(payload.key) ?? "subtask"}${str(payload.outcome) && !ok ? ` (${str(payload.outcome)})` : ""}`,
      };
    }
    case "verification.completed": {
      const verdict = str(payload.verdict);
      return {
        seq,
        tone: verdict === "pass" ? "success" : verdict === "fail" ? "error" : "warning",
        text: `Verification: ${verdict ?? "done"}`,
      };
    }
    case "route":
      return {
        seq,
        tone: "info",
        text: `Routed from ${str(payload.from) ?? "?"} to ${str(payload.to) ?? "?"}${str(payload.reason) ? `: ${str(payload.reason)}` : ""}`,
      };
    default:
      return null;
  }
}

function parsePlan(value: unknown): PlanStep[] | null {
  if (!Array.isArray(value)) return null;
  const steps: PlanStep[] = [];
  for (const raw of value) {
    if (typeof raw !== "object" || raw === null) return null;
    const item = raw as Record<string, unknown>;
    const status = item.status;
    steps.push({
      index: typeof item.index === "number" ? item.index : steps.length,
      title: str(item.title) ?? "",
      tool: str(item.tool),
      error_code: str(item.error_code),
      status:
        status === "running" || status === "done" || status === "failed" || status === "skipped"
          ? status
          : "pending",
    });
  }
  return steps;
}

/**
 * The run as shown on screen: the server snapshot, advanced by persisted events only.
 * Nothing here is estimated or animated. A terminal snapshot always wins over events.
 */
export function reduceProgress(run: AgentRun, events: readonly LiveEvent[]): RunProgress {
  const ordered = mergeEvents(events);
  let status: RunStatus = run.status;
  let plan: PlanStep[] = run.plan.map((step) => ({ ...step }));
  let error: RunProgress["error"] = null;
  let limitReached: string | null = null;
  const awaiting = new Set<string>();
  const activity: ActivityLine[] = [];
  const stepErrors: Record<number, string> = {};
  let sawStatus = false;

  for (const event of ordered) {
    const line = describeEvent(event);
    if (line) activity.push(line);
    const { payload } = event;
    switch (event.type) {
      case "status": {
        const parsed = runStatusSchema.safeParse(payload.status);
        if (parsed.success) {
          status = parsed.data;
          sawStatus = true;
        }
        break;
      }
      case "plan": {
        const steps = parsePlan(payload.steps);
        if (steps) plan = steps;
        break;
      }
      case "step.started": {
        const step = plan.find((s) => s.index === payload.index);
        if (step) step.status = "running";
        break;
      }
      case "step.completed": {
        const step = plan.find((s) => s.index === payload.index);
        const outcome = str(payload.outcome) ?? "ok";
        if (step) step.status = OK_OUTCOMES.has(outcome) ? "done" : "failed";
        if (!OK_OUTCOMES.has(outcome) && typeof payload.index === "number") {
          stepErrors[payload.index] = outcome;
        }
        break;
      }
      case "approval.waiting":
        for (const id of strList(payload.changeset_ids)) awaiting.add(id);
        break;
      case "approval.resolved": {
        const id = str(payload.changeset_id);
        if (id) awaiting.delete(id);
        break;
      }
      case "error":
        error = {
          code: str(payload.code) ?? "error",
          message: str(payload.message) ?? "The run failed.",
          retryable: payload.retryable === true,
        };
        break;
      case "limit.reached":
        limitReached = str(payload.limit);
        break;
      case "cancelled":
        status = "cancelled";
        sawStatus = true;
        break;
    }
  }

  if (isTerminalStatus(run.status)) {
    status = run.status;
    plan = run.plan.length > 0 ? run.plan.map((s) => ({ ...s })) : plan;
  } else if (!sawStatus) {
    status = run.status;
  }
  // After a retry the old terminal event stays in history while the snapshot is already
  // queued again: a failed/cancelled event cannot outrank a non-terminal snapshot.
  if (!isTerminalStatus(run.status) && (status === "failed" || status === "cancelled")) {
    status = run.status;
  }
  // After a retry the old error event stays in history; it applies only to a failed run.
  if (status !== "failed") error = null;
  if (status === "failed" && !error && run.error_code) {
    error = { code: run.error_code, message: "The run failed.", retryable: false };
  }
  if (status !== "waiting_approval") awaiting.clear();
  for (const step of plan) {
    if (step.status === "failed" && step.error_code) stepErrors[step.index] = step.error_code;
  }
  return {
    status,
    plan,
    error,
    limitReached,
    awaitingChangesetIds: [...awaiting],
    activity,
    stepErrors,
  };
}

export type RunOutcomeView =
  | { kind: "none" }
  | { kind: "all_failed"; failed: number; total: number }
  | { kind: "partial"; failed: number; total: number };

/**
 * The truthful outcome of a finished run (M9 contract): a failed run with
 * `all_steps_failed`, or a completed run whose `result.outcome` is `partial`/`failed`.
 */
export function runOutcome(run: AgentRun, status: RunStatus = run.status): RunOutcomeView {
  const counts = run.result.steps;
  const failedSteps = run.plan.filter((s) => s.status === "failed").length;
  const failed = counts?.failed ?? failedSteps;
  const total = counts ? counts.done + counts.failed + counts.not_run : run.plan.length;
  if (status === "failed" && run.error_code === ALL_STEPS_FAILED) {
    return { kind: "all_failed", failed, total };
  }
  if (status === "completed" && run.result.outcome === "failed") {
    return { kind: "all_failed", failed, total };
  }
  if (status === "completed" && run.result.outcome === "partial") {
    return { kind: "partial", failed, total };
  }
  return { kind: "none" };
}

export const ALL_STEPS_FAILED = "all_steps_failed";

/** "1 of 3 steps failed". */
export function failedStepsText(failed: number, total: number): string {
  return total > 0
    ? `${failed} of ${total} ${total === 1 ? "step" : "steps"} failed`
    : `${failed} ${failed === 1 ? "step" : "steps"} failed`;
}

export const ERROR_MESSAGES: Record<string, string> = {
  llm_invalid_output: "The model did not return a usable plan. Retrying often works.",
  llm_unavailable: "The language model is unavailable right now.",
  llm_timeout: "The language model took too long to answer.",
  llm_rate_limited: "The language model is rate limited. Try again in a moment.",
  agent_not_configured: "The agent is not configured on this server.",
  tool_unavailable: "A tool the plan needed is not available.",
  internal_error: "The agent failed unexpectedly.",
  forbidden: "You do not have permission to make that change in this workspace.",
  timeout: "The run took too long and was stopped.",
  all_steps_failed: "None of the steps succeeded.",
  document_service_unavailable: STEP_FAILURE_REASONS.document_service_unavailable!,
  limit_timeout: "The run reached its time limit and was stopped.",
};

export function runErrorMessage(code: string | null | undefined): string {
  if (!code) return "The run failed.";
  return ERROR_MESSAGES[code] ?? `The run failed (${code}).`;
}

export function canCancel(status: RunStatus): boolean {
  return !isTerminalStatus(status);
}

export function canRetry(status: RunStatus): boolean {
  return status === "failed";
}

/** Whole milliseconds as "850 ms" / "1.2 s". */
export function formatDuration(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return "–";
  return ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`;
}
