import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { TooltipProvider } from "@devasya/ui/components/tooltip";

const endpoints = vi.hoisted(() => ({
  listRecentPages: vi.fn(),
  listPageChildren: vi.fn(),
  createPage: vi.fn(),
  getPage: vi.fn(),
  updatePage: vi.fn(),
  archivePage: vi.fn(),
  bootstrap: vi.fn(),
}));
vi.mock("@/lib/api/endpoints", () => endpoints);
const changesets = vi.hoisted(() => ({
  listChangesets: vi.fn(),
  getChangeset: vi.fn(),
  approveChangeset: vi.fn(),
  rejectChangeset: vi.fn(),
  undoChangeset: vi.fn(),
}));
vi.mock("@/lib/api/changesets", () => changesets);
const agents = vi.hoisted(() => ({
  createAgentRun: vi.fn(),
  listAgentRuns: vi.fn(),
  getAgentRun: vi.fn(),
  cancelAgentRun: vi.fn(),
  retryAgentRun: vi.fn(),
  streamRunEvents: vi.fn(),
  newIdempotencyKey: () => "k",
}));
vi.mock("@/lib/api/agents", () => agents);
const caps = vi.hoisted(() => ({ getCapabilities: vi.fn() }));
vi.mock("@/lib/api/capabilities", () => caps);
const health = vi.hoisted(() => ({
  fetchHealth: vi.fn(async () => ({ service: "api", version: "1", environment: "test" })),
}));
vi.mock("@/lib/api/health", () => health);
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
  usePathname: () => "/home",
}));
vi.mock("@/features/auth/session-provider", () => ({
  useSessionUser: () => ({ id: "u1", email: null, displayName: "Ada Lovelace", avatarUrl: null }),
}));
vi.mock("@/features/workspace/workspace-provider", () => ({
  useWorkspaceState: () => ({
    status: "ready",
    workspace: { id: "ws-1", role: "owner", name: "Ada's workspace", is_sample: false },
    workspaces: [],
    profile: { display_name: "Ada Lovelace" },
    selectWorkspace: () => undefined,
  }),
}));

import { InboxView } from "../inbox/inbox-view";
import { SettingsView } from "../settings/settings-view";
import { ApiUnreachableAlert } from "../shell/api-status";
import { NavList, SettingsNavLink } from "../shell/nav-list";
import { HomeView } from "./home-view";

const FORBIDDEN = /\bM[1-9]\b|Coming in|Planned for/;
const WORKFLOW_NAMES = /\b(plan_execute|maintenance|complex|research)\b/i;
const unavailable = { available: false, reason: "Not configured on this server.", code: "x" };

function renderAll(ui: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <TooltipProvider>{ui}</TooltipProvider>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  window.localStorage.clear();
  endpoints.listRecentPages.mockResolvedValue([]);
  endpoints.listPageChildren.mockResolvedValue([]);
  changesets.listChangesets.mockResolvedValue({ items: [], next_cursor: null });
  agents.listAgentRuns.mockResolvedValue({ items: [], next_cursor: null });
  caps.getCapabilities.mockResolvedValue({
    ask: unavailable,
    delegate: unavailable,
    capture: unavailable,
    voice: unavailable,
    semantic_search: unavailable,
    mcp_server: unavailable,
  });
});

describe("user-visible copy", () => {
  it("Home has no milestone language or internal workflow names, and shows first-run guidance", async () => {
    renderAll(<HomeView />);
    expect(await screen.findByRole("heading", { name: "Get started" })).toBeInTheDocument();
    expect(await screen.findByText("Nothing waiting for review")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Welcome, Ada");
    expect(screen.getByText(/Ada's workspace/)).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /Explore the sample workspace/ }),
    ).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(FORBIDDEN);
    expect(document.body.textContent).not.toMatch(WORKFLOW_NAMES);
  });

  it("onboarding can be dismissed and stays dismissed for this user", async () => {
    const { unmount } = renderAll(<HomeView />);
    (await screen.findByRole("button", { name: "Dismiss getting started" })).click();
    expect(await screen.findByText("Nothing waiting for review")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Get started" })).not.toBeInTheDocument();
    unmount();
    renderAll(<HomeView />);
    expect(await screen.findByText("Nothing waiting for review")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Get started" })).not.toBeInTheDocument();
  });

  it("Capture, Settings and navigation have no milestone language", async () => {
    renderAll(
      <>
        <NavList />
        <SettingsNavLink />
        <InboxView />
        <SettingsView />
      </>,
    );
    expect(await screen.findByText("Nothing captured yet")).toBeInTheDocument();
    expect(await screen.findAllByText("Not configured on this server.")).not.toHaveLength(0);
    expect(screen.getByRole("link", { name: "Open Responsible AI" })).toHaveAttribute(
      "href",
      "/responsible-ai",
    );
    expect(screen.queryByText(/Everything else is planned/)).not.toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(FORBIDDEN);
  });

  it("shows the API indicator only when the API is unreachable", async () => {
    const first = renderAll(<ApiUnreachableAlert />);
    await vi.waitFor(() => expect(health.fetchHealth).toHaveBeenCalled());
    expect(screen.queryByRole("alert")).toBeNull();
    first.unmount();
    health.fetchHealth.mockRejectedValue(new Error("down"));
    renderAll(<ApiUnreachableAlert />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Can't reach Devasya");
  });
});
