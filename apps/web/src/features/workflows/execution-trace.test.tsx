import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ExecutionTraceView, VerificationPanel } from "./execution-trace";
import { buildTrace } from "./trace";

const ID = "11111111-1111-4111-8111-111111111111";
const sub = (key: string, agent: string, extra: Record<string, unknown> = {}) => ({
  id: ID,
  key,
  agent,
  title: `Title ${key}`,
  depends_on: [] as string[],
  status: "pending",
  attempts: 0,
  error_code: null,
  output: {},
  started_at: null,
  completed_at: null,
  ...extra,
});

describe("ExecutionTraceView", () => {
  it("shows an honest empty state", () => {
    render(<ExecutionTraceView trace={buildTrace([], [])} finished={false} />);
    expect(screen.getByTestId("trace-empty")).toHaveTextContent("Subtasks appear once");
  });

  it("renders agent groups with dependencies, attempts and errors", () => {
    const trace = buildTrace(
      [
        sub("gather", "research", {
          status: "done",
          attempts: 1,
          output: { summary: "Found 3 notes" },
        }),
        sub("check", "verification", {
          depends_on: ["gather"],
          status: "failed",
          attempts: 2,
          error_code: "llm_timeout",
        }),
      ],
      [],
    );
    render(<ExecutionTraceView trace={trace} finished />);
    const groups = screen.getAllByTestId("agent-group");
    expect(groups.map((g) => g.getAttribute("data-agent"))).toEqual(["research", "verification"]);
    expect(screen.getByRole("region", { name: "Research agent" })).toHaveTextContent(
      "Found 3 notes",
    );
    const check = within(groups[1]!).getByTestId("subtask");
    expect(check).toHaveAttribute("data-subtask-status", "failed");
    expect(check).toHaveTextContent("2 attempts");
    expect(within(check).getByTestId("subtask-depends")).toHaveTextContent("gather(Done)");
    expect(within(check).getByTestId("subtask-error")).toHaveTextContent("llm_timeout");
    expect(screen.getByText("2 of 2 subtasks finished.")).toBeVisible();
  });
});

describe("VerificationPanel", () => {
  it("shows the verdict, confidence and unsupported claims", () => {
    render(
      <VerificationPanel
        result={{
          verdict: "revise",
          unsupportedClaims: ["Launch is in May"],
          unsupportedCount: 1,
          confidence: 0.4,
          source: "event",
        }}
      />,
    );
    expect(screen.getByTestId("verification-verdict")).toHaveTextContent("Verdict: Revise");
    expect(screen.getByTestId("verification-confidence")).toHaveTextContent("40%");
    expect(screen.getByTestId("unsupported-claims")).toHaveTextContent("Launch is in May");
  });

  it("says when there is no result", () => {
    render(<VerificationPanel result={null} />);
    expect(screen.getByTestId("verification-pending")).toBeVisible();
  });
});
