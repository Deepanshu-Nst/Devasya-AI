import { render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api/errors";
import {
  evaluationSummaryListSchema,
  modelListSchema,
  raiOverviewSchema,
  securityEventListSchema,
} from "@/lib/api/responsible-ai-schemas";

const ID = "11111111-1111-4111-8111-111111111111";

type Q = {
  isPending: boolean;
  isError: boolean;
  error: unknown;
  data: unknown;
  refetch: () => void;
};
const ok = (data: unknown): Q => ({
  isPending: false,
  isError: false,
  error: null,
  data,
  refetch: vi.fn(),
});
const failed = (error: unknown): Q => ({
  isPending: false,
  isError: true,
  error,
  data: undefined,
  refetch: vi.fn(),
});
const pending: Q = {
  isPending: true,
  isError: false,
  error: null,
  data: undefined,
  refetch: vi.fn(),
};

const state = {
  role: "owner" as "owner" | "editor" | "viewer",
  overview: ok(raiOverviewSchema.parse({})) as Q,
  events: ok([]) as Q,
  models: ok([]) as Q,
  evaluations: ok([]) as Q,
};

vi.mock("../workspace/use-workspace", () => ({
  useWorkspaceScope: () => ({ userId: ID, workspaceId: ID, role: state.role }),
  canEditRole: () => true,
}));
vi.mock("./use-responsible-ai", () => ({
  useRaiOverview: () => state.overview,
  useSecurityEvents: () => state.events,
  useRaiModels: () => state.models,
  useRaiEvaluations: () => state.evaluations,
}));

import { ResponsibleAiView } from "./responsible-ai-view";

beforeEach(() => {
  state.role = "owner";
  state.overview = ok(raiOverviewSchema.parse({}));
  state.events = ok([]);
  state.models = ok([]);
  state.evaluations = ok([]);
});

describe("ResponsibleAiView", () => {
  it("is not available to non-owners", () => {
    state.role = "editor";
    render(<ResponsibleAiView />);
    expect(screen.getByRole("heading", { level: 1, name: "Not available" })).toBeVisible();
    expect(screen.queryByText("Security events")).toBeNull();
  });

  it("treats a 404 overview as not available", () => {
    state.overview = failed(new ApiError("nope", "not-found", { status: 404 }));
    render(<ResponsibleAiView />);
    expect(screen.getByTestId("rai-unavailable")).toBeVisible();
  });

  it("shows empty states and 'not reported' instead of invented numbers", () => {
    render(<ResponsibleAiView />);
    expect(screen.getByRole("heading", { level: 1, name: "Responsible AI" })).toBeVisible();
    const overview = screen.getByTestId("rai-overview");
    expect(within(overview).getAllByText("Not reported by the server.")).toHaveLength(5);
    // The only number is the contract's 30-day window in the card title.
    expect(overview.textContent!.replace("(last 30 days)", "")).not.toMatch(/\d/);
    expect(screen.getByTestId("rai-events-empty")).toBeVisible();
    expect(screen.getByTestId("rai-models-empty")).toBeVisible();
    expect(screen.getByTestId("rai-evaluations-empty")).toBeVisible();
    expect(screen.getByTestId("rai-limitations")).toBeVisible();
  });

  it("shows a retryable error per section", () => {
    state.models = failed(new ApiError("down", "network"));
    state.overview = pending;
    render(<ResponsibleAiView />);
    expect(screen.getByText("Loading the overview…")).toBeVisible();
    const error = screen.getByTestId("rai-error");
    expect(error).toHaveTextContent("Could not load models.");
    within(error).getByRole("button", { name: "Retry" }).click();
    expect(state.models.refetch).toHaveBeenCalled();
  });

  it("renders real rows from the API", () => {
    state.overview = ok(
      raiOverviewSchema.parse({
        window_days: 30,
        security_events: {
          total: 3,
          by_category: { prompt_injection: 2, tool_denied: 1 },
          by_source: { ask: 3 },
        },
        agent_runs: { by_status: { completed: 4 }, verification: { pass: 3, revise: 1 } },
        ask: { abstentions: 2 },
        graph: { inferred: 7, confirmed: 5 },
        retention: { security_events_days: 90, voice_sessions_days: 0 },
      }),
    );
    state.events = ok(
      securityEventListSchema.parse({
        items: [
          {
            id: 1,
            category: "prompt_injection",
            source: "ask",
            severity: "high",
            detector: "pattern:v1",
            details: { score: 0.9, spans: 1 },
            run_id: null,
            created_at: "2026-01-01T00:00:00Z",
          },
        ],
      }),
    );
    state.models = ok(
      modelListSchema.parse([
        {
          task: "reranking",
          name: "devasya-reranker",
          version: "1.0.0",
          base_model: "cross-encoder/ms-marco-MiniLM-L-6-v2",
          dataset_version: "1.0.0",
          metrics: { "ndcg@10": 0.81234 },
          sha256: "abcdef0123456789abcdef",
          active: true,
          valid: true,
        },
      ]),
    );
    state.evaluations = ok(
      evaluationSummaryListSchema.parse([
        {
          kind: "security",
          run_id: "security-20260101T000000Z-abc1234",
          dataset: "security",
          dataset_version: "1",
          synthetic: true,
          git_sha: "abc1234def",
          created_at: "2026-01-01T00:00:00Z",
          summary: { detection_rate: 0.95 },
        },
      ]),
    );
    render(<ResponsibleAiView />);
    const security = screen.getByTestId("rai-security-card");
    expect(security).toHaveTextContent("Security events (last 30 days)");
    expect(security).toHaveTextContent("prompt injection2");
    expect(screen.getByTestId("rai-agent-card")).toHaveTextContent("pass3");
    expect(screen.getByTestId("rai-abstentions")).toHaveTextContent("2");
    expect(screen.getByTestId("rai-graph-card")).toHaveTextContent("Inferred (not verified)7");
    const retention = screen.getByTestId("rai-retention-card");
    expect(retention).toHaveTextContent("security events90 days");
    expect(retention).toHaveTextContent("voice sessionsKept");
    expect(screen.getByTestId("rai-events")).toHaveTextContent("pattern:v1");
    expect(screen.getByTestId("rai-events")).toHaveTextContent("score: 0.900");
    const models = screen.getByTestId("rai-models");
    expect(models).toHaveTextContent("abcdef012345");
    expect(models).not.toHaveTextContent("abcdef0123456789abcdef");
    expect(models).toHaveTextContent("Active");
    expect(models).toHaveTextContent("ndcg@10: 0.812");
    const link = within(screen.getByTestId("rai-evaluations")).getByRole("link");
    expect(link).toHaveAttribute("href", "/evaluation?run=security-20260101T000000Z-abc1234");
    expect(screen.getByTestId("rai-evaluations")).toHaveTextContent("abc1234");
    // Wide tables scroll inside keyboard-focusable, named regions (axe scrollable-region-focusable).
    for (const name of ["Security events", "Model registry", "Latest evaluation report per kind"]) {
      const region = screen.getByRole("region", { name: `${name} table` });
      expect(region).toHaveAttribute("tabindex", "0");
      expect(within(region).getByRole("table")).toBeInTheDocument();
    }
  });
});
