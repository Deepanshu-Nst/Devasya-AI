import type { AgentSubtask } from "@/lib/api/agents-schemas";

import type { LiveEvent } from "../delegate/run-state";

/**
 * The execution trace of a multi-agent run: the persisted subtasks (REST snapshot) advanced
 * by persisted run events only. Nothing is estimated; a subtask the snapshot does not list
 * yet appears as soon as a real event names it.
 */

export const AGENT_ORDER = [
  "supervisor",
  "research",
  "knowledge",
  "planning",
  "execution",
  "verification",
] as const;
export type AgentName = (typeof AGENT_ORDER)[number];

export const AGENT_LABELS: Record<AgentName, string> = {
  supervisor: "Supervisor",
  research: "Research",
  knowledge: "Knowledge",
  planning: "Planning",
  execution: "Execution",
  verification: "Verification",
};

export const AGENT_DESCRIPTIONS: Record<AgentName, string> = {
  supervisor: "Splits the request into subtasks, routes them and combines the results.",
  research: "Gathers evidence from the workspace and the knowledge graph.",
  knowledge: "Relates findings to existing pages and proposes page updates.",
  planning: "Turns the objective into a bounded plan with dependencies.",
  execution: "Carries out approved tool steps. Workspace writes are proposals.",
  verification: "Checks claims against the cited evidence.",
};

export type SubtaskStatus = "pending" | "running" | "done" | "failed" | "skipped" | "cancelled";
const SUBTASK_STATUSES: readonly SubtaskStatus[] = [
  "pending",
  "running",
  "done",
  "failed",
  "skipped",
  "cancelled",
];
const TERMINAL_SUBTASK: readonly SubtaskStatus[] = ["done", "failed", "skipped", "cancelled"];

export const SUBTASK_STATUS_LABELS: Record<SubtaskStatus, string> = {
  pending: "Pending",
  running: "Running",
  done: "Done",
  failed: "Failed",
  skipped: "Skipped",
  cancelled: "Cancelled",
};

export interface TraceDependency {
  key: string;
  title: string;
  status: SubtaskStatus | null;
  /** The dependency is not (yet) listed among the run's subtasks. */
  missing: boolean;
}

export interface TraceSubtask {
  key: string;
  agent: string;
  title: string;
  status: SubtaskStatus;
  attempts: number;
  errorCode: string | null;
  dependsOn: TraceDependency[];
  /** Longest dependency chain above this subtask (0 = no dependencies). */
  level: number;
  output: Record<string, unknown>;
  startedAt: string | null;
  completedAt: string | null;
  /** Outcome reported by the latest `subtask.completed` event. */
  outcome: string | null;
}

export interface TraceGroup {
  agent: string;
  label: string;
  description: string | null;
  subtasks: TraceSubtask[];
}

export type Verdict = "pass" | "revise" | "fail";
export interface VerificationResult {
  verdict: Verdict;
  /** Unsupported claims as text, when the server sent them as a list. */
  unsupportedClaims: string[];
  /** Number of unsupported claims (list length or the number the server sent). */
  unsupportedCount: number;
  /** 0..1, or null when the server did not report one. */
  confidence: number | null;
  /** Where the verdict came from. */
  source: "event" | "subtask";
}

export interface RouteStep {
  seq: number;
  from: string;
  to: string;
  reason: string | null;
}

export interface ExecutionTrace {
  groups: TraceGroup[];
  subtaskCount: number;
  /** Subtasks in a terminal status. */
  finishedCount: number;
  verification: VerificationResult | null;
  routes: RouteStep[];
  /** Number of subtasks in the supervisor's latest `supervisor.plan` event, if any. */
  plannedCount: number | null;
}

function str(value: unknown): string | null {
  return typeof value === "string" && value !== "" ? value : null;
}

export function normalizeStatus(value: unknown): SubtaskStatus {
  return SUBTASK_STATUSES.includes(value as SubtaskStatus) ? (value as SubtaskStatus) : "pending";
}

export function isAgentName(value: string): value is AgentName {
  return (AGENT_ORDER as readonly string[]).includes(value);
}

export function agentLabel(agent: string): string {
  return isAgentName(agent) ? AGENT_LABELS[agent] : agent;
}

function claimText(value: unknown): string | null {
  if (typeof value === "string") return value || null;
  if (typeof value === "object" && value !== null) {
    const item = value as Record<string, unknown>;
    return str(item.text) ?? str(item.claim) ?? null;
  }
  return null;
}

function parseConfidence(value: unknown): number | null {
  if (typeof value !== "number" || !Number.isFinite(value)) return null;
  if (value > 1 && value <= 100) return value / 100;
  return value >= 0 && value <= 1 ? value : null;
}

/** A verdict payload (`verification.completed` event or the verification subtask output). */
export function parseVerification(
  payload: Record<string, unknown>,
  source: VerificationResult["source"],
): VerificationResult | null {
  const verdict = payload.verdict;
  if (verdict !== "pass" && verdict !== "revise" && verdict !== "fail") return null;
  const raw = payload.unsupported_claims;
  let claims: string[] = [];
  let count = 0;
  if (Array.isArray(raw)) {
    claims = raw.map(claimText).filter((c): c is string => c !== null);
    count = raw.length;
  } else if (typeof raw === "number" && Number.isFinite(raw) && raw >= 0) {
    count = Math.round(raw);
  }
  return {
    verdict,
    unsupportedClaims: claims,
    unsupportedCount: count,
    confidence: parseConfidence(payload.confidence),
    source,
  };
}

interface MutableSubtask {
  key: string;
  agent: string;
  title: string;
  status: SubtaskStatus;
  attempts: number;
  errorCode: string | null;
  dependsOn: string[];
  output: Record<string, unknown>;
  startedAt: string | null;
  completedAt: string | null;
  outcome: string | null;
  fromSnapshot: boolean;
}

function computeLevels(byKey: Map<string, MutableSubtask>): Map<string, number> {
  const levels = new Map<string, number>();
  const visiting = new Set<string>();
  const visit = (key: string): number => {
    const known = levels.get(key);
    if (known !== undefined) return known;
    const item = byKey.get(key);
    if (!item || visiting.has(key)) return -1; // unknown dependency or a cycle
    visiting.add(key);
    let level = 0;
    for (const dep of item.dependsOn) level = Math.max(level, visit(dep) + 1);
    visiting.delete(key);
    levels.set(key, level);
    return level;
  };
  for (const key of byKey.keys()) visit(key);
  return levels;
}

/**
 * Groups subtasks by agent (fixed agent order, unknown agents last) and orders each group
 * by dependency level, then by first appearance.
 */
export function buildTrace(
  subtasks: readonly AgentSubtask[],
  events: readonly LiveEvent[],
): ExecutionTrace {
  const byKey = new Map<string, MutableSubtask>();
  for (const row of subtasks) {
    byKey.set(row.key, {
      key: row.key,
      agent: row.agent,
      title: row.title,
      status: normalizeStatus(row.status),
      attempts: row.attempts,
      errorCode: row.error_code,
      dependsOn: [...row.depends_on],
      output: row.output,
      startedAt: row.started_at,
      completedAt: row.completed_at,
      outcome: null,
      fromSnapshot: true,
    });
  }

  let verificationEvent: VerificationResult | null = null;
  let plannedCount: number | null = null;
  const routes: RouteStep[] = [];
  const ordered = [...events].sort((a, b) => a.seq - b.seq);

  const ensure = (payload: Record<string, unknown>): MutableSubtask | null => {
    const key = str(payload.key);
    if (!key) return null;
    let item = byKey.get(key);
    if (!item) {
      item = {
        key,
        agent: str(payload.agent) ?? "supervisor",
        title: str(payload.title) ?? key,
        status: "pending",
        attempts: 0,
        errorCode: null,
        dependsOn: Array.isArray(payload.depends_on)
          ? payload.depends_on.filter((d): d is string => typeof d === "string")
          : [],
        output: {},
        startedAt: null,
        completedAt: null,
        outcome: null,
        fromSnapshot: false,
      };
      byKey.set(key, item);
    }
    return item;
  };

  for (const event of ordered) {
    const { payload } = event;
    switch (event.type) {
      case "supervisor.plan": {
        const list = Array.isArray(payload.subtasks) ? payload.subtasks : null;
        if (list) {
          plannedCount = list.length;
          for (const raw of list) {
            if (typeof raw === "object" && raw !== null) ensure(raw as Record<string, unknown>);
          }
        }
        break;
      }
      case "subtask.started": {
        const item = ensure(payload);
        if (item && !TERMINAL_SUBTASK.includes(item.status)) item.status = "running";
        break;
      }
      case "subtask.completed": {
        const item = ensure(payload);
        if (!item) break;
        item.outcome = str(payload.outcome);
        // The snapshot is authoritative once it reports a terminal status.
        if (!(item.fromSnapshot && TERMINAL_SUBTASK.includes(item.status))) {
          const status = normalizeStatus(payload.status);
          item.status = status === "pending" ? "done" : status;
        }
        break;
      }
      case "verification.completed":
        verificationEvent = parseVerification(payload, "event") ?? verificationEvent;
        break;
      case "route": {
        const from = str(payload.from);
        const to = str(payload.to);
        if (from && to) routes.push({ seq: event.seq, from, to, reason: str(payload.reason) });
        break;
      }
    }
  }

  const levels = computeLevels(byKey);
  const items = [...byKey.values()];
  const appearance = new Map(items.map((item, index) => [item.key, index]));
  const toTrace = (item: MutableSubtask): TraceSubtask => ({
    key: item.key,
    agent: item.agent,
    title: item.title,
    status: item.status,
    attempts: item.attempts,
    errorCode: item.errorCode,
    dependsOn: item.dependsOn.map((dep) => {
      const target = byKey.get(dep);
      return {
        key: dep,
        title: target?.title ?? dep,
        status: target?.status ?? null,
        missing: !target,
      };
    }),
    level: Math.max(0, levels.get(item.key) ?? 0),
    output: item.output,
    startedAt: item.startedAt,
    completedAt: item.completedAt,
    outcome: item.outcome,
  });

  const agentRank = (agent: string) => {
    const index = (AGENT_ORDER as readonly string[]).indexOf(agent);
    return index === -1 ? AGENT_ORDER.length : index;
  };
  const agents = [...new Set(items.map((item) => item.agent))].sort(
    (a, b) => agentRank(a) - agentRank(b) || a.localeCompare(b),
  );
  const groups: TraceGroup[] = agents.map((agent) => ({
    agent,
    label: agentLabel(agent),
    description: isAgentName(agent) ? AGENT_DESCRIPTIONS[agent] : null,
    subtasks: items
      .filter((item) => item.agent === agent)
      .map(toTrace)
      .sort(
        (a, b) => a.level - b.level || (appearance.get(a.key) ?? 0) - (appearance.get(b.key) ?? 0),
      ),
  }));

  let verification = verificationEvent;
  if (!verification) {
    const verifier = [...items].reverse().find((item) => item.agent === "verification");
    if (verifier) verification = parseVerification(verifier.output, "subtask");
  }

  return {
    groups,
    subtaskCount: items.length,
    finishedCount: items.filter((item) => TERMINAL_SUBTASK.includes(item.status)).length,
    verification,
    routes,
    plannedCount,
  };
}

export const VERDICT_LABELS: Record<Verdict, string> = {
  pass: "Pass",
  revise: "Revise",
  fail: "Fail",
};

export function formatConfidence(value: number | null): string {
  return value === null ? "Not reported" : `${Math.round(value * 100)}%`;
}

/** Short text fields of a subtask output worth showing inline (sanitized by the server). */
export function outputHighlights(
  output: Record<string, unknown>,
): { label: string; text: string }[] {
  const fields: [string, string][] = [
    ["summary", "Summary"],
    ["answer", "Answer"],
    ["objective", "Objective"],
    ["reason", "Reason"],
  ];
  const lines: { label: string; text: string }[] = [];
  for (const [key, label] of fields) {
    const value = str(output[key]);
    if (value) lines.push({ label, text: value.length > 600 ? `${value.slice(0, 600)}…` : value });
  }
  for (const [key, value] of Object.entries(output)) {
    if (Array.isArray(value) && value.length > 0) {
      lines.push({
        label: key.replaceAll("_", " "),
        text: `${value.length} item${value.length === 1 ? "" : "s"}`,
      });
    }
  }
  return lines;
}
