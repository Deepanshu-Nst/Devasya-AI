import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({
  listPageChildren: vi.fn(),
  createPage: vi.fn(),
  getPage: vi.fn(),
  updatePage: vi.fn(),
  archivePage: vi.fn(),
}));
vi.mock("@/lib/api/endpoints", () => api);
const push = vi.hoisted(() => vi.fn());
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));
vi.mock("@/features/auth/session-provider", () => ({
  useSessionUser: () => ({ id: "u1", email: null, displayName: null, avatarUrl: null }),
}));
vi.mock("@/features/workspace/workspace-provider", () => ({
  useWorkspaceState: () => ({
    status: "ready",
    workspace: { id: "ws-1", role: "owner", name: "Personal" },
    workspaces: [],
    profile: {},
    selectWorkspace: () => undefined,
  }),
}));

import { PagesView } from "./pages-view";

function renderView() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  return render(<PagesView />, { wrapper });
}

beforeEach(() => vi.clearAllMocks());

describe("PagesView", () => {
  it("shows the empty state and creates the first page", async () => {
    api.listPageChildren.mockResolvedValue([]);
    api.createPage.mockResolvedValue({ id: "new-1" });
    renderView();
    expect(await screen.findByText("No pages yet")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Home" })).toHaveAttribute("href", "/ask");
    expect(screen.queryByRole("link", { name: /Capture/ })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "New page" }));
    await waitFor(() =>
      expect(api.createPage).toHaveBeenCalledWith("ws-1", { title: "", parent_page_id: null }),
    );
    await waitFor(() => expect(push).toHaveBeenCalledWith("/pages/new-1"));
  });

  it("lists real pages as links", async () => {
    api.listPageChildren.mockResolvedValue([
      { id: "p1", title: "Roadmap", icon: null, has_children: false },
      { id: "p2", title: "", icon: "📌", has_children: false },
    ]);
    renderView();
    expect(await screen.findByRole("link", { name: "Roadmap" })).toHaveAttribute(
      "href",
      "/pages/p1",
    );
    expect(screen.getByRole("link", { name: /Untitled/ })).toHaveAttribute("href", "/pages/p2");
    expect(screen.queryByText("No pages yet")).not.toBeInTheDocument();
  });

  it("shows an error state with retry", async () => {
    api.listPageChildren.mockRejectedValueOnce(new Error("boom"));
    api.listPageChildren.mockResolvedValue([]);
    renderView();
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not load pages");
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("No pages yet")).toBeInTheDocument();
  });
});
