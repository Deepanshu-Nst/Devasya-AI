import { describe, expect, it } from "vitest";

import type { AgentRun } from "@/lib/api/agents-schemas";

import {
  canCancel,
  canRetry,
  describeEvent,
  formatDuration,
  lastSeq,
  mergeEvents,
  reduceProgress,
  runErrorMessage,
  type LiveEvent,
  failedStepsText,
  runOutcome,
  stepFailureReason,
  toolLabel,
} from "./run-state";

const ID = "11111111-1111-4111-8111-111111111111";

function run(overrides: Partial<AgentRun> = {}): AgentRun {
  return {
    id: ID,
    workspace_id: ID,
    workflow: "delegate",
    context: {},
    conversation_id: null,
    source: "web",
    request: "do it",
    status: "running",
    current_step: null,
    plan: [],
    summary: null,
    result: { citations: [], changeset_ids: [], answer: null, outcome: null, steps: null },
    usage: {
      steps: 0,
      tool_calls: 0,
      llm_calls: 0,
      prompt_tokens: 0,
      completion_tokens: 0,
      external_calls: 0,
    },
    limits: {},
    error_code: null,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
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

describe("mergeEvents", () => {
  it("dedupes by seq and sorts", () => {
    const merged = mergeEvents(
      [ev(2, "status"), ev(1, "plan")],
      [ev(2, "status"), ev(3, "summary")],
    );
    expect(merged.map((e) => e.seq)).toEqual([1, 2, 3]);
    expect(lastSeq(merged)).toBe(3);
    expect(lastSeq([])).toBe(0);
  });
});

describe("reduceProgress", () => {
  const plan = [
    { index: 0, title: "Search", tool: "search_workspace", status: "pending", error_code: null },
    { index: 1, title: "Append", tool: "append_to_page", status: "pending", error_code: null },
  ];

  it("derives plan statuses and status only from events", () => {
    const events = [
      ev(1, "status", { status: "planning" }),
      ev(2, "plan", { steps: plan }),
      ev(3, "status", { status: "running" }),
      ev(4, "step.started", { index: 0, title: "Search" }),
      ev(5, "step.completed", { index: 0, outcome: "ok" }),
      ev(6, "step.started", { index: 1, title: "Append" }),
    ];
    const progress = reduceProgress(run({ status: "queued" }), events);
    expect(progress.status).toBe("running");
    expect(progress.plan.map((s) => s.status)).toEqual(["done", "running"]);
    expect(progress.activity).toHaveLength(6);
  });

  it("marks failed steps by outcome", () => {
    const progress = reduceProgress(run(), [
      ev(1, "plan", { steps: plan }),
      ev(2, "step.completed", { index: 0, outcome: "forbidden" }),
    ]);
    expect(progress.plan[0]?.status).toBe("failed");
  });

  it("tracks approvals still awaiting a decision, only while waiting", () => {
    const events = [
      ev(1, "approval.waiting", { changeset_ids: ["a", "b"] }),
      ev(2, "status", { status: "waiting_approval" }),
      ev(3, "approval.resolved", { changeset_id: "a", status: "applied" }),
    ];
    const waiting = reduceProgress(run({ status: "waiting_approval" }), events);
    expect(waiting.status).toBe("waiting_approval");
    expect(waiting.awaitingChangesetIds).toEqual(["b"]);
    const resumed = reduceProgress(run({ status: "running" }), [
      ...events,
      ev(4, "status", { status: "running" }),
    ]);
    expect(resumed.awaitingChangesetIds).toEqual([]);
  });

  it("a terminal snapshot wins over older events", () => {
    const progress = reduceProgress(
      run({ status: "completed", plan: plan.map((p) => ({ ...p, status: "done" as const })) }),
      [ev(1, "status", { status: "running" })],
    );
    expect(progress.status).toBe("completed");
    expect(progress.plan.every((s) => s.status === "done")).toBe(true);
  });

  it("surfaces errors only for failed runs", () => {
    const events = [
      ev(1, "error", { code: "llm_invalid_output", message: "bad", retryable: false }),
      ev(2, "status", { status: "failed" }),
    ];
    const failed = reduceProgress(
      run({ status: "failed", error_code: "llm_invalid_output" }),
      events,
    );
    expect(failed.error?.code).toBe("llm_invalid_output");
    const retried = reduceProgress(run({ status: "queued" }), [
      ...events,
      ev(3, "status", { status: "queued" }),
    ]);
    expect(retried.error).toBeNull();
  });

  it("falls back to the snapshot when there are no status events", () => {
    expect(reduceProgress(run({ status: "queued" }), []).status).toBe("queued");
  });

  it("a retried run is not shown as failed because of its old failure events", () => {
    const events = [ev(1, "error", { code: "x" }), ev(2, "status", { status: "failed" })];
    const progress = reduceProgress(run({ status: "queued" }), events);
    expect(progress.status).toBe("queued");
    expect(progress.error).toBeNull();
  });
});

describe("describeEvent", () => {
  it("describes tools and proposals in plain words", () => {
    const started = describeEvent(ev(1, "tool.started", { tool: "get_page" }));
    expect(started?.text).toBe("Opening a page…");
    expect(started?.detail).toBe("get_page");
    expect(
      describeEvent(
        ev(5, "tool.completed", {
          tool: "append_to_page",
          ok: false,
          error_code: "document_service_unavailable",
        }),
      )?.text,
    ).toBe(
      "Proposing an addition failed. Devasya couldn't open your pages. An administrator needs to configure the document service (COLLAB_INTERNAL_SECRET).",
    );
    expect(
      describeEvent(
        ev(2, "tool.completed", { tool: "get_page", ok: false, error_code: "forbidden" }),
      )?.tone,
    ).toBe("error");
    expect(describeEvent(ev(3, "changeset.proposed", { summary: "Add list" }))?.text).toContain(
      "Add list",
    );
    expect(describeEvent(ev(4, "unknown.type"))).toBeNull();
  });
});

describe("helpers", () => {
  it("gates actions by status", () => {
    expect(canCancel("running")).toBe(true);
    expect(canCancel("waiting_approval")).toBe(true);
    expect(canCancel("completed")).toBe(false);
    expect(canRetry("failed")).toBe(true);
    expect(canRetry("cancelled")).toBe(false);
  });

  it("formats durations and error codes", () => {
    expect(formatDuration(850)).toBe("850 ms");
    expect(formatDuration(1234)).toBe("1.2 s");
    expect(formatDuration(null)).toBe("–");
    expect(runErrorMessage("llm_invalid_output")).toMatch(/usable plan/);
    expect(runErrorMessage("weird")).toContain("weird");
  });
});

describe("toolLabel", () => {
  it("maps known tools and tidies unknown ones", () => {
    expect(toolLabel("search_workspace")).toBe("Searched the workspace");
    expect(toolLabel("get_page_blocks")).toBe("Read a page");
    expect(toolLabel("append_to_page")).toBe("Proposed an addition");
    expect(toolLabel("prepare_page_changes")).toBe("Prepared edits");
    expect(toolLabel("create_page")).toBe("Proposed a new page");
    expect(toolLabel("archive_page")).toBe("Proposed archiving a page");
    expect(toolLabel("fancy_new_tool")).toBe("Fancy new tool");
  });
});

describe("runOutcome", () => {
  it("reports a failed run where every step failed", () => {
    const outcome = runOutcome(
      run({
        status: "failed",
        error_code: "all_steps_failed",
        result: {
          citations: [],
          changeset_ids: [],
          answer: null,
          outcome: "failed",
          steps: { done: 0, failed: 1, not_run: 0 },
        },
      }),
    );
    expect(outcome).toEqual({ kind: "all_failed", failed: 1, total: 1 });
  });

  it("reports partial completion with step counts", () => {
    const outcome = runOutcome(
      run({
        status: "completed",
        result: {
          citations: [],
          changeset_ids: [],
          answer: null,
          outcome: "partial",
          steps: { done: 2, failed: 1, not_run: 0 },
        },
      }),
    );
    expect(outcome).toEqual({ kind: "partial", failed: 1, total: 3 });
    expect(failedStepsText(outcome.kind === "partial" ? outcome.failed : 0, 3)).toBe(
      "1 of 3 steps failed",
    );
  });

  it("is neutral for older payloads without an outcome", () => {
    expect(runOutcome(run({ status: "completed" }))).toEqual({ kind: "none" });
  });

  it("collects step failure codes from events and the plan", () => {
    const progress = reduceProgress(
      run({
        status: "running",
        plan: [
          {
            index: 0,
            title: "Append",
            tool: "append_to_page",
            status: "pending",
            error_code: null,
          },
        ],
      }),
      [ev(1, "step.completed", { index: 0, outcome: "document_service_unavailable" })],
    );
    expect(progress.stepErrors).toEqual({ 0: "document_service_unavailable" });
    expect(stepFailureReason("document_service_unavailable")).toContain("COLLAB_INTERNAL_SECRET");
  });
});
