import { describe, expect, it } from "vitest";

import { agentRunDetailSchema, type AgentSubtask } from "@/lib/api/agents-schemas";

import type { LiveEvent } from "../delegate/run-state";
import { buildTrace, formatConfidence, parseVerification } from "./trace";

const ID = "11111111-1111-4111-8111-111111111111";

function subtask(overrides: Partial<AgentSubtask> & { key: string; agent: string }): AgentSubtask {
  return {
    id: ID,
    title: overrides.key,
    depends_on: [],
    status: "pending",
    attempts: 0,
    error_code: null,
    output: {},
    started_at: null,
    completed_at: null,
    ...overrides,
  };
}

const ev = (seq: number, type: string, payload: Record<string, unknown> = {}): LiveEvent => ({
  seq,
  type,
  payload,
});

describe("buildTrace", () => {
  it("groups subtasks by agent in the fixed agent order and orders by dependency level", () => {
    const trace = buildTrace(
      [
        subtask({ key: "verify", agent: "verification", depends_on: ["answer"] }),
        subtask({ key: "answer", agent: "research", depends_on: ["gather"] }),
        subtask({ key: "gather", agent: "research" }),
        subtask({ key: "relate", agent: "knowledge", depends_on: ["gather"] }),
      ],
      [],
    );
    expect(trace.groups.map((g) => g.agent)).toEqual(["research", "knowledge", "verification"]);
    expect(trace.groups[0]!.subtasks.map((s) => s.key)).toEqual(["gather", "answer"]);
    expect(trace.groups[0]!.subtasks.map((s) => s.level)).toEqual([0, 1]);
    const verify = trace.groups[2]!.subtasks[0]!;
    expect(verify.level).toBe(2);
    expect(verify.dependsOn).toEqual([
      { key: "answer", title: "answer", status: "pending", missing: false },
    ]);
    expect(trace.subtaskCount).toBe(4);
    expect(trace.finishedCount).toBe(0);
  });

  it("advances status from real events only and keeps a terminal snapshot", () => {
    const trace = buildTrace(
      [
        subtask({ key: "a", agent: "research" }),
        subtask({ key: "b", agent: "research", status: "failed", error_code: "tool_unavailable" }),
      ],
      [
        ev(2, "subtask.completed", { key: "a", agent: "research", status: "done", outcome: "ok" }),
        ev(1, "subtask.started", { key: "a", agent: "research" }),
        ev(3, "subtask.completed", { key: "b", agent: "research", status: "done" }),
      ],
    );
    const [a, b] = trace.groups[0]!.subtasks;
    expect(a!.status).toBe("done");
    expect(a!.outcome).toBe("ok");
    // The snapshot said failed: an event cannot overrule a terminal snapshot.
    expect(b!.status).toBe("failed");
    expect(b!.errorCode).toBe("tool_unavailable");
    expect(trace.finishedCount).toBe(2);
  });

  it("shows subtasks named by events before the snapshot lists them", () => {
    const trace = buildTrace(
      [],
      [
        ev(1, "supervisor.plan", {
          subtasks: [
            { key: "r1", agent: "research", title: "Find notes" },
            { key: "v1", agent: "verification", title: "Check", depends_on: ["r1", "x9"] },
          ],
        }),
        ev(2, "subtask.started", { key: "r1", agent: "research" }),
      ],
    );
    expect(trace.plannedCount).toBe(2);
    expect(trace.groups.map((g) => g.agent)).toEqual(["research", "verification"]);
    expect(trace.groups[0]!.subtasks[0]).toMatchObject({ title: "Find notes", status: "running" });
    expect(trace.groups[1]!.subtasks[0]!.dependsOn[1]).toMatchObject({ key: "x9", missing: true });
  });

  it("survives dependency cycles and unknown agents/statuses", () => {
    const trace = buildTrace(
      [
        subtask({ key: "a", agent: "research", depends_on: ["b"] }),
        subtask({ key: "b", agent: "research", depends_on: ["a"] }),
        subtask({ key: "c", agent: "librarian", status: "weird" }),
      ],
      [],
    );
    expect(trace.groups.map((g) => g.agent)).toEqual(["research", "librarian"]);
    expect(trace.groups[1]!.label).toBe("librarian");
    expect(trace.groups[1]!.subtasks[0]!.status).toBe("pending");
  });

  it("reads the verdict from verification.completed, else from the verification output", () => {
    const fromEvent = buildTrace(
      [subtask({ key: "v", agent: "verification", output: { verdict: "fail" } })],
      [
        ev(4, "verification.completed", {
          verdict: "revise",
          unsupported_claims: ["Ana leads Apollo", { text: "Launch is in May" }],
          confidence: 0.62,
        }),
      ],
    );
    expect(fromEvent.verification).toEqual({
      verdict: "revise",
      unsupportedClaims: ["Ana leads Apollo", "Launch is in May"],
      unsupportedCount: 2,
      confidence: 0.62,
      source: "event",
    });
    const fromOutput = buildTrace(
      [
        subtask({
          key: "v",
          agent: "verification",
          output: { verdict: "pass", unsupported_claims: 0, confidence: 0.9 },
        }),
      ],
      [],
    );
    expect(fromOutput.verification).toMatchObject({ verdict: "pass", source: "subtask" });
    expect(buildTrace([], []).verification).toBeNull();
  });

  it("collects route events", () => {
    const trace = buildTrace(
      [],
      [ev(5, "route", { from: "verification", to: "research", reason: "retry" })],
    );
    expect(trace.routes).toEqual([
      { seq: 5, from: "verification", to: "research", reason: "retry" },
    ]);
  });
});

describe("parseVerification", () => {
  it("rejects unknown verdicts and out-of-range confidence", () => {
    expect(parseVerification({ verdict: "maybe" }, "event")).toBeNull();
    expect(parseVerification({ verdict: "pass", confidence: 7 }, "event")!.confidence).toBe(0.07);
    expect(parseVerification({ verdict: "pass", confidence: -1 }, "event")!.confidence).toBeNull();
    expect(formatConfidence(null)).toBe("Not reported");
    expect(formatConfidence(0.815)).toBe("82%");
  });
});

describe("agent run detail schema (M6 fields)", () => {
  const base = {
    run: {
      id: ID,
      workspace_id: ID,
      conversation_id: null,
      source: "web",
      request: "r",
      status: "running",
      current_step: null,
      plan: [],
      summary: null,
      result: {},
      usage: {},
      limits: {},
      error_code: null,
      created_at: "2026-01-01T00:00:00Z",
      updated_at: "2026-01-01T00:00:00Z",
      started_at: null,
      completed_at: null,
    },
    events: [],
    tool_calls: [],
    changesets: [],
  };

  it("defaults to the M4 delegate workflow without subtasks", () => {
    const parsed = agentRunDetailSchema.parse(base);
    expect(parsed.run.workflow).toBe("delegate");
    expect(parsed.run.context).toEqual({});
    expect(parsed.subtasks).toEqual([]);
  });

  it("parses workflow, context and subtasks", () => {
    const parsed = agentRunDetailSchema.parse({
      ...base,
      run: { ...base.run, workflow: "maintenance", context: { page_id: ID } },
      subtasks: [
        {
          id: ID,
          key: "k1",
          agent: "knowledge",
          title: "Relate",
          depends_on: [],
          status: "running",
          attempts: 1,
          error_code: null,
          output: {},
          started_at: "2026-01-01T00:00:00Z",
          completed_at: null,
        },
      ],
    });
    expect(parsed.run.workflow).toBe("maintenance");
    expect(parsed.run.context).toEqual({ page_id: ID });
    expect(parsed.subtasks[0]!.agent).toBe("knowledge");
  });
});
