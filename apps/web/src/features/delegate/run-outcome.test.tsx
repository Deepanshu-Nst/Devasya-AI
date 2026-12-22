import { render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { agentRunDetailSchema } from "@/lib/api/agents-schemas";

import { RunStatusBadge } from "./run-status-badge";

const ID = "11111111-1111-4111-8111-111111111111";
const NOW = "2026-01-01T00:00:00Z";
const live = { data: null as unknown };

vi.mock("./use-delegate", () => ({
  useRunLive: () => ({
    query: { isPending: false, isError: false, data: live.data, refetch: vi.fn() },
    events: [],
    connection: "idle",
    resume: vi.fn(),
  }),
  useCancelRun: () => ({ isPending: false, isError: false, mutate: vi.fn() }),
  useRetryRun: () => ({ isPending: false, isError: false, mutate: vi.fn() }),
}));
vi.mock("../changesets/changeset-review", () => ({ ChangesetReview: () => null }));

import { RunDetail } from "./run-detail";

function detail(run: Record<string, unknown>, extra: Record<string, unknown> = {}) {
  return agentRunDetailSchema.parse({
    run: {
      id: ID,
      workspace_id: ID,
      conversation_id: null,
      source: "web",
      request: "Add a follow-up list",
      status: "completed",
      current_step: null,
      plan: [],
      summary: null,
      result: { citations: [], changeset_ids: [] },
      usage: {},
      limits: {},
      error_code: null,
      created_at: NOW,
      updated_at: NOW,
      started_at: NOW,
      completed_at: NOW,
      ...run,
    },
    events: [],
    tool_calls: [],
    changesets: [],
    ...extra,
  });
}

describe("RunStatusBadge", () => {
  it("shows the truthful outcome", () => {
    const { rerender } = render(<RunStatusBadge status="completed" outcome="partial" />);
    expect(screen.getByTestId("run-status")).toHaveTextContent("Completed with issues");
    rerender(<RunStatusBadge status="completed" />);
    expect(screen.getByTestId("run-status")).toHaveTextContent("Completed");
    rerender(<RunStatusBadge status="failed" outcome="all_failed" />);
    expect(screen.getByTestId("run-status")).toHaveTextContent("Failed");
  });
});

describe("RunDetail outcomes", () => {
  it("explains a run where every step failed, with the per-step reason", () => {
    live.data = detail(
      {
        status: "failed",
        error_code: "all_steps_failed",
        plan: [
          {
            index: 0,
            title: "Append the list",
            tool: "append_to_page",
            status: "failed",
            error_code: "document_service_unavailable",
          },
        ],
        result: {
          citations: [],
          changeset_ids: [],
          outcome: "failed",
          steps: { done: 0, failed: 1, not_run: 0 },
        },
      },
      {
        tool_calls: [
          {
            id: ID,
            tool_name: "append_to_page",
            origin: "builtin",
            permission: "write",
            status: "failed",
            error_code: "document_service_unavailable",
            duration_ms: 12,
            changeset_id: null,
            created_at: NOW,
          },
        ],
      },
    );
    render(<RunDetail runId={ID} />);
    const error = screen.getByTestId("run-error");
    expect(error).toHaveTextContent("None of the steps succeeded");
    expect(error).toHaveTextContent("1 of 1 step failed");
    expect(within(error).getByTestId("run-step-failures")).toHaveTextContent(
      "Append the list: Devasya couldn't open your pages. An administrator needs to configure the document service (COLLAB_INTERNAL_SECRET).",
    );
    // Raw tool names only in tooltips.
    const call = screen.getByTestId("tool-call");
    expect(call).toHaveTextContent("Proposed an addition");
    expect(call).not.toHaveTextContent("append_to_page");
    expect(within(call).getByTitle("append_to_page")).toBeInTheDocument();
  });

  it("marks a partly failed run as completed with issues", () => {
    live.data = detail({
      status: "completed",
      plan: [
        { index: 0, title: "Search", tool: "search_workspace", status: "done" },
        { index: 1, title: "Read", tool: "get_page_blocks", status: "done" },
        {
          index: 2,
          title: "Append",
          tool: "append_to_page",
          status: "failed",
          error_code: "forbidden",
        },
      ],
      result: {
        citations: [],
        changeset_ids: [],
        outcome: "partial",
        steps: { done: 2, failed: 1, not_run: 0 },
      },
    });
    render(<RunDetail runId={ID} />);
    expect(screen.getByTestId("run-status")).toHaveTextContent("Completed with issues");
    expect(screen.getByTestId("run-partial")).toHaveTextContent("1 of 3 steps failed");
    expect(screen.getByTestId("run-partial")).toHaveTextContent(
      "Append: You do not have permission to change that page.",
    );
    expect(screen.getByTestId("plan-steps")).toHaveTextContent("Searched the workspace");
    expect(screen.queryByTestId("run-error")).toBeNull();
  });
});
