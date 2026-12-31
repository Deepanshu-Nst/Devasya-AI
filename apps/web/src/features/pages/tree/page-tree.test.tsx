import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api/errors";
import type { PageDetail, PageNode } from "@/lib/api/schemas";

const api = vi.hoisted(() => ({
  listPageChildren: vi.fn(),
  createPage: vi.fn(),
  updatePage: vi.fn(),
  archivePage: vi.fn(),
  getPage: vi.fn(),
}));
vi.mock("@/lib/api/endpoints", () => api);

const router = vi.hoisted(() => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => router, usePathname: () => "/pages" }));

const workspace = vi.hoisted(() => ({ role: "owner" as "owner" | "editor" | "viewer" }));
vi.mock("@/features/auth/session-provider", () => ({
  useSessionUser: () => ({ id: "user-1", email: null, displayName: null, avatarUrl: null }),
}));
vi.mock("@/features/workspace/workspace-provider", () => ({
  useWorkspaceState: () => ({
    status: "ready",
    workspace: { id: "ws-1", role: workspace.role, name: "Personal" },
    workspaces: [],
    profile: {},
    selectWorkspace: () => undefined,
  }),
}));

import { PageTree } from "./page-tree";

const ts = "2026-01-01T00:00:00+00:00";
function node(id: string, title: string, extra: Partial<PageNode> = {}): PageNode {
  return {
    id,
    workspace_id: "ws-1",
    parent_page_id: null,
    title,
    icon: null,
    position: 1,
    has_children: false,
    created_at: ts,
    updated_at: ts,
    ...extra,
  };
}
function detail(n: PageNode): PageDetail {
  return {
    ...n,
    created_by: "user-1",
    archived_at: null,
    ancestors: [],
    document_name: "d",
    can_edit: true,
  };
}

function renderTree(activePageId: string | null = null) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: 30_000 } },
  });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  );
  return render(<PageTree activePageId={activePageId} />, { wrapper });
}

const alpha = node("a1", "Alpha", { has_children: true });
const beta = node("b1", "Beta");
const child = node("c1", "Child of Alpha", { parent_page_id: "a1" });

beforeEach(() => {
  vi.clearAllMocks();
  workspace.role = "owner";
  api.listPageChildren.mockImplementation(async (_ws: string, parent: string | null) =>
    parent === null ? [alpha, beta] : parent === "a1" ? [child] : [],
  );
});

describe("PageTree", () => {
  it("renders root pages as a WAI-ARIA tree and highlights the current page", async () => {
    renderTree("b1");
    const tree = await screen.findByRole("tree", { name: "Pages" });
    const items = within(tree).getAllByRole("treeitem");
    expect(items.map((i) => i.getAttribute("aria-level"))).toEqual(["1", "1"]);
    expect(screen.getByRole("treeitem", { name: "Alpha" })).toHaveAttribute(
      "aria-expanded",
      "false",
    );
    expect(screen.getByRole("treeitem", { name: "Beta" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("treeitem", { name: "Beta" })).not.toHaveAttribute("aria-expanded");
    // Only the first item is a tab stop (roving tabindex).
    expect(items.filter((i) => i.tabIndex === 0)).toHaveLength(1);
  });

  it("shows a loading state, then an empty state", async () => {
    api.listPageChildren.mockResolvedValueOnce([]);
    renderTree();
    expect(screen.getByText("Loading…")).toBeInTheDocument();
    expect(await screen.findByText(/No pages yet/)).toBeInTheDocument();
    expect(screen.queryByRole("tree")).not.toBeInTheDocument();
  });

  it("shows an error with retry", async () => {
    api.listPageChildren.mockRejectedValueOnce(new ApiError("down", "network"));
    renderTree();
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not load pages");
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByRole("tree", { name: "Pages" })).toBeInTheDocument();
  });

  it("expands a node lazily with ArrowRight and collapses with ArrowLeft", async () => {
    renderTree();
    const alphaItem = await screen.findByRole("treeitem", { name: "Alpha" });
    expect(api.listPageChildren).toHaveBeenCalledTimes(1); // root only
    alphaItem.focus();
    await userEvent.keyboard("{ArrowRight}");
    expect(await screen.findByRole("treeitem", { name: "Child of Alpha" })).toHaveAttribute(
      "aria-level",
      "2",
    );
    expect(api.listPageChildren).toHaveBeenLastCalledWith("ws-1", "a1", expect.anything());
    expect(alphaItem).toHaveAttribute("aria-expanded", "true");
    await userEvent.keyboard("{ArrowLeft}");
    expect(screen.queryByRole("treeitem", { name: "Child of Alpha" })).not.toBeInTheDocument();
  });

  it("moves focus with arrow keys, Home and End", async () => {
    renderTree();
    const alphaItem = await screen.findByRole("treeitem", { name: "Alpha" });
    const betaItem = screen.getByRole("treeitem", { name: "Beta" });
    alphaItem.focus();
    await userEvent.keyboard("{ArrowDown}");
    expect(betaItem).toHaveFocus();
    await userEvent.keyboard("{ArrowUp}");
    expect(alphaItem).toHaveFocus();
    await userEvent.keyboard("{End}");
    expect(betaItem).toHaveFocus();
    await userEvent.keyboard("{Home}");
    expect(alphaItem).toHaveFocus();
  });

  it("opens the page with Enter", async () => {
    renderTree();
    (await screen.findByRole("treeitem", { name: "Beta" })).focus();
    await userEvent.keyboard("{Enter}");
    expect(router.push).toHaveBeenCalledWith("/pages/b1");
  });

  it("creates a root page and navigates to it", async () => {
    api.createPage.mockResolvedValue(detail(node("n1", "")));
    renderTree();
    await screen.findByRole("tree");
    await userEvent.click(screen.getByRole("button", { name: "Create page" }));
    await waitFor(() =>
      expect(api.createPage).toHaveBeenCalledWith("ws-1", { title: "", parent_page_id: null }),
    );
    await waitFor(() => expect(router.push).toHaveBeenCalledWith("/pages/n1"));
    await waitFor(() => expect(api.listPageChildren.mock.calls.length).toBeGreaterThan(1)); // invalidated
  });

  it("creates a nested page from the row action", async () => {
    api.createPage.mockResolvedValue(detail(node("n2", "", { parent_page_id: "b1" })));
    renderTree();
    await screen.findByRole("tree");
    await userEvent.click(screen.getByRole("button", { name: "Create a page inside Beta" }));
    await waitFor(() =>
      expect(api.createPage).toHaveBeenCalledWith("ws-1", { title: "", parent_page_id: "b1" }),
    );
  });

  it("renames inline with F2 and updates optimistically", async () => {
    let resolve!: (value: PageDetail) => void;
    api.updatePage.mockReturnValue(new Promise<PageDetail>((r) => (resolve = r)));
    renderTree();
    (await screen.findByRole("treeitem", { name: "Beta" })).focus();
    await userEvent.keyboard("{F2}");
    const input = await screen.findByRole("textbox", { name: "Page title" });
    await userEvent.clear(input);
    await userEvent.type(input, "Gamma{Enter}");
    expect(api.updatePage).toHaveBeenCalledWith("ws-1", "b1", { title: "Gamma" });
    expect(await screen.findByRole("treeitem", { name: "Gamma" })).toBeInTheDocument(); // before the API answers
    resolve(detail(node("b1", "Gamma")));
  });

  it("rolls the rename back and reports the error when the API fails", async () => {
    api.updatePage.mockRejectedValue(new ApiError("no", "forbidden", { status: 403 }));
    renderTree();
    (await screen.findByRole("treeitem", { name: "Beta" })).focus();
    await userEvent.keyboard("{F2}");
    const input = await screen.findByRole("textbox", { name: "Page title" });
    await userEvent.clear(input);
    await userEvent.type(input, "Nope{Enter}");
    expect(await screen.findByRole("alert")).toHaveTextContent("do not have permission");
    await waitFor(() => expect(screen.getByRole("treeitem", { name: "Beta" })).toBeInTheDocument());
    expect(screen.queryByRole("treeitem", { name: "Nope" })).not.toBeInTheDocument();
  });

  it("cancels a rename with Escape", async () => {
    renderTree();
    (await screen.findByRole("treeitem", { name: "Beta" })).focus();
    await userEvent.keyboard("{F2}");
    await userEvent.type(await screen.findByRole("textbox", { name: "Page title" }), "x{Escape}");
    expect(api.updatePage).not.toHaveBeenCalled();
    expect(screen.getByRole("treeitem", { name: "Beta" })).toBeInTheDocument();
  });

  it("archives with Delete after confirmation", async () => {
    api.archivePage.mockResolvedValue(undefined);
    renderTree("b1");
    (await screen.findByRole("treeitem", { name: "Beta" })).focus();
    await userEvent.keyboard("{Delete}");
    const dialog = await screen.findByRole("dialog", { name: "Archive page?" });
    expect(api.archivePage).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole("button", { name: "Archive" }));
    await waitFor(() => expect(api.archivePage).toHaveBeenCalledWith("ws-1", "b1"));
    await waitFor(() => expect(router.push).toHaveBeenCalledWith("/pages")); // current page was archived
  });

  it("does not archive when the confirmation is cancelled", async () => {
    renderTree();
    (await screen.findByRole("treeitem", { name: "Beta" })).focus();
    await userEvent.keyboard("{Delete}");
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(api.archivePage).not.toHaveBeenCalled();
  });

  it("moves a page to a new parent through the dialog", async () => {
    api.updatePage.mockResolvedValue(detail(node("b1", "Beta", { parent_page_id: "a1" })));
    renderTree();
    const betaLink = await screen.findByRole("link", { name: "Beta", hidden: true });
    await userEvent.pointer({ keys: "[MouseRight]", target: betaLink });
    await userEvent.click(await screen.findByRole("menuitem", { name: "Move to…" }));
    const dialog = await screen.findByRole("dialog");
    // The moved page itself is not offered as a destination.
    expect(within(dialog).queryByRole("button", { name: "Beta" })).not.toBeInTheDocument();
    await userEvent.click(await within(dialog).findByRole("button", { name: "Alpha" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Move" }));
    await waitFor(() =>
      expect(api.updatePage).toHaveBeenCalledWith("ws-1", "b1", { move: { parent_page_id: "a1" } }),
    );
  });

  it("renames from the row's more-actions menu", async () => {
    api.updatePage.mockResolvedValue(detail(node("b1", "Gamma")));
    renderTree();
    await screen.findByRole("tree");
    await userEvent.click(screen.getByRole("button", { name: "More actions for Beta" }));
    await userEvent.click(await screen.findByRole("menuitem", { name: "Rename" }));
    const input = await screen.findByRole("textbox", { name: "Page title" });
    expect(input).toHaveFocus();
    await userEvent.clear(input);
    await userEvent.type(input, "Gamma{Enter}");
    expect(api.updatePage).toHaveBeenCalledWith("ws-1", "b1", { title: "Gamma" });
  });

  it("hides every editing affordance for viewers", async () => {
    workspace.role = "viewer";
    renderTree();
    const betaItem = await screen.findByRole("treeitem", { name: "Beta" });
    expect(screen.queryByRole("button", { name: "Create page" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Create a page inside/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /More actions for/ })).not.toBeInTheDocument();
    betaItem.focus();
    await userEvent.keyboard("{F2}{Delete}");
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});
