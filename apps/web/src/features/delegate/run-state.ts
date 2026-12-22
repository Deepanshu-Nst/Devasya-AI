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
}

export interface RunProgress {
  status: RunStatus;
  plan: PlanStep[];
  error: { code: string; message: string; retryable: boolean } | null;
  limitReached: string | null;
  /** Ids from `approval.waiting` that no `approval.resolved` event has closed. */
  awaitingChangesetIds: string[];
  activity: ActivityLine[];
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
          : `Step ${Number(payload.index ?? 0) + 1} failed (${outcome})`,
      };
    }
    case "tool.started":
      return { seq, tone: "info", text: `Calling ${str(payload.tool) ?? "tool"}` };
    case "tool.completed": {
      const ok = payload.ok === true;
      const tool = str(payload.tool) ?? "tool";
      return {
        seq,
        tone: ok ? "success" : "error",
        text: ok ? `${tool} finished` : `${tool} failed (${str(payload.error_code) ?? "error"})`,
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
        if (step) step.status = OK_OUTCOMES.has(str(payload.outcome) ?? "ok") ? "done" : "failed";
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
  return { status, plan, error, limitReached, awaitingChangesetIds: [...awaiting], activity };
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
