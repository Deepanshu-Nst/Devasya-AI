import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const changesets = vi.hoisted(() => ({
  listChangesets: vi.fn(),
  getChangeset: vi.fn(),
  approveChangeset: vi.fn(),
  rejectChangeset: vi.fn(),
  undoChangeset: vi.fn(),
}));
vi.mock("@/lib/api/changesets", () => changesets);
vi.mock("@/features/auth/session-provider", () => ({
  useSessionUser: () => ({ id: "u1", email: null, displayName: null, avatarUrl: null }),
}));
vi.mock("@/features/workspace/workspace-provider", () => ({
  useWorkspaceState: () => ({
    status: "ready",
    workspace: { id: "ws-1", role: "owner", name: "Personal", is_sample: false },
    workspaces: [],
    profile: {},
    selectWorkspace: () => undefined,
  }),
}));

import { ReviewView } from "./review-view";

function cs(id: string, status: string, extra: Record<string, unknown> = {}) {
  return {
    id,
    workspace_id: "ws-1",
    page_id: `page-${id}`,
    page_title: `Page ${id}`,
    agent_run_id: null,
    origin: "agent",
    operation_type: "update",
    status,
    summary: `Summary ${id}`,
    error_code: null,
    reverts_changeset_id: null,
    reverted_by_changeset_id: null,
    created_at: new Date(Date.now() - 2 * 3600_000).toISOString(),
    approved_at: null,
    applied_at: null,
    reverted_at: null,
    ...extra,
  };
}

function renderView() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <ReviewView />
    </QueryClientProvider>,
  );
}

beforeEach(() => vi.clearAllMocks());

describe("ReviewView", () => {
  it("lists pending changes with page, origin, age and review link", async () => {
    changesets.listChangesets.mockImplementation(
      async (_ws: string, filter: { status?: string }) =>
        filter.status === "awaiting_approval"
          ? {
              items: [
                cs("a", "awaiting_approval"),
                cs("b", "awaiting_approval", { origin: "mcp" }),
              ],
              next_cursor: null,
            }
          : {
              items: [
                cs("a", "awaiting_approval"),
                cs("c", "applied"),
                cs("d", "rejected"),
                cs("e", "draft"),
              ],
              next_cursor: null,
            },
    );
    renderView();
    const pending = await screen.findByRole("list", { name: "Waiting for review" });
    const rows = within(pending).getAllByTestId("review-row");
    expect(rows).toHaveLength(2);
    expect(within(rows[0]!).getByRole("link", { name: "Summary a" })).toHaveAttribute(
      "href",
      "/delegate/changesets/a",
    );
    expect(within(rows[0]!).getByRole("link", { name: "Page a" })).toHaveAttribute(
      "href",
      "/pages/page-a",
    );
    expect(rows[0]).toHaveTextContent("Devasya");
    expect(rows[0]).not.toHaveTextContent(/agent/i);
    expect(rows[0]).toHaveTextContent("2 hours ago");
    expect(rows[1]).toHaveTextContent("Connected app");

    const decided = await screen.findByRole("list", { name: "Recently decided" });
    const decidedRows = within(decided).getAllByTestId("review-row");
    expect(decidedRows.map((row) => row.textContent)).toEqual([
      expect.stringContaining("Applied"),
      expect.stringContaining("Rejected"),
    ]);
  });

  it("shows honest empty states", async () => {
    changesets.listChangesets.mockResolvedValue({ items: [], next_cursor: null });
    renderView();
    expect(
      await screen.findByRole("heading", { name: "Nothing waiting for review" }),
    ).toBeInTheDocument();
    expect(await screen.findByText("No decisions yet.")).toBeInTheDocument();
  });

  it("shows an error with retry", async () => {
    changesets.listChangesets.mockRejectedValue(new Error("boom"));
    renderView();
    expect((await screen.findAllByRole("alert"))[0]).toHaveTextContent("Couldn't load changes");
  });
});
