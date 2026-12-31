import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api/errors";
import type { PageDetail } from "@/lib/api/schemas";

const api = vi.hoisted(() => ({
  getPage: vi.fn(),
  updatePage: vi.fn(),
  listPageChildren: vi.fn(),
  createPage: vi.fn(),
  archivePage: vi.fn(),
}));
vi.mock("@/lib/api/endpoints", () => api);
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
  usePathname: () => "/pages/p1",
}));
vi.mock("@/lib/supabase/access-token", () => ({ getAccessToken: async () => "t" }));
const editorStatus = vi.hoisted(() => ({ report: null as null | ((s: unknown) => void) }));
vi.mock("@/features/editor/editor-root", () => ({
  PageEditorImpl: (props: {
    canEdit: boolean;
    documentName: string;
    user: { name: string };
    onStatusChange?: (s: unknown) => void;
  }) => {
    editorStatus.report = props.onStatusChange ?? null;
    return (
      <div data-testid="editor" data-can-edit={String(props.canEdit)}>
        {props.documentName} as {props.user.name}
      </div>
    );
  },
}));
vi.mock("@/features/auth/session-provider", () => ({
  useSessionUser: () => ({
    id: "u1",
    email: "ada@example.test",
    displayName: "Ada",
    avatarUrl: null,
  }),
}));
vi.mock("@/features/workspace/workspace-provider", () => ({
  useWorkspaceState: () => ({
    status: "ready",
    workspace: { id: "ws-1", role: "owner", name: "Personal" },
    workspaces: [],
    profile: { display_name: "Ada Lovelace", avatar_url: null, email: null, id: "u1" },
    selectWorkspace: () => undefined,
  }),
}));

import { PageView } from "./page-view";

function page(extra: Partial<PageDetail> = {}): PageDetail {
  return {
    id: "p1",
    workspace_id: "ws-1",
    parent_page_id: "root",
    title: "Roadmap",
    icon: "📌",
    position: 1,
    has_children: false,
    created_at: "",
    updated_at: "",
    created_by: "u1",
    archived_at: null,
    ancestors: [{ id: "root", title: "Company", icon: null }],
    document_name: "workspace/ws-1/page/p1",
    can_edit: true,
    ...extra,
  };
}

function renderView() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  return render(<PageView pageId="p1" />, { wrapper });
}

beforeEach(() => vi.clearAllMocks());

describe("PageView", () => {
  it("renders breadcrumb, editable title and the editor with props from PageDetail", async () => {
    api.getPage.mockResolvedValue(page());
    renderView();
    expect(await screen.findByRole("textbox", { name: "Page title" })).toHaveValue("Roadmap");
    expect(screen.getByRole("navigation", { name: "Breadcrumb" })).toHaveTextContent("Company");
    const editor = await screen.findByTestId("editor");
    expect(editor).toHaveTextContent("workspace/ws-1/page/p1 as Ada Lovelace");
    expect(editor).toHaveAttribute("data-can-edit", "true");
  });

  it("makes the title read-only for viewers", async () => {
    api.getPage.mockResolvedValue(page({ can_edit: false }));
    renderView();
    expect(await screen.findByRole("heading", { level: 1, name: "Roadmap" })).toBeInTheDocument();
    expect(screen.queryByRole("textbox", { name: "Page title" })).not.toBeInTheDocument();
    expect(await screen.findByTestId("editor")).toHaveAttribute("data-can-edit", "false");
  });

  it("shows a not-found state for a 404", async () => {
    api.getPage.mockRejectedValue(new ApiError("nf", "not-found", { status: 404 }));
    renderView();
    expect(
      await screen.findByRole("heading", { level: 1, name: "Page not found" }),
    ).toBeInTheDocument();
    expect(screen.queryByTestId("editor")).not.toBeInTheDocument();
  });

  it("shows a retryable error for other failures", async () => {
    api.getPage.mockRejectedValueOnce(new ApiError("down", "network"));
    api.getPage.mockResolvedValue(page());
    renderView();
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not load this page");
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByRole("textbox", { name: "Page title" })).toBeInTheDocument();
  });

  it("saves title edits after a debounce", async () => {
    api.getPage.mockResolvedValue(page());
    api.updatePage.mockResolvedValue(page({ title: "Roadmap 2" }));
    renderView();
    const input = await screen.findByRole("textbox", { name: "Page title" });
    await userEvent.type(input, " 2");
    expect(api.updatePage).not.toHaveBeenCalled();
    await vi.waitFor(
      () => expect(api.updatePage).toHaveBeenCalledWith("ws-1", "p1", { title: "Roadmap 2" }),
      {
        timeout: 2000,
      },
    );
    expect(await screen.findByText("Saved")).toBeInTheDocument();
  });

  it("merges title and document sync into one indicator", async () => {
    api.getPage.mockResolvedValue(page());
    renderView();
    await screen.findByTestId("editor");
    const status = screen.getByTestId("title-save-status");
    expect(status).toHaveAttribute("data-state", "idle");
    act(() => editorStatus.report?.({ sync: "connecting", readOnly: false, people: [] }));
    expect(status).toHaveTextContent("Connecting…");
    act(() => editorStatus.report?.({ sync: "synced", readOnly: false, people: [] }));
    expect(status).toHaveTextContent(/^Saved$/);
    expect(screen.getAllByText("Saved")).toHaveLength(1);
    act(() => editorStatus.report?.({ sync: "offline", readOnly: false, people: [] }));
    expect(status).toHaveTextContent("Offline");
  });

  it("changes the page icon from the picker", async () => {
    api.getPage.mockResolvedValue(page());
    api.updatePage.mockResolvedValue(page({ icon: "🚀" }));
    renderView();
    await userEvent.click(await screen.findByRole("button", { name: "Change page icon" }));
    await userEvent.click(await screen.findByRole("menuitem", { name: "Use 🚀" }));
    await vi.waitFor(() =>
      expect(api.updatePage).toHaveBeenCalledWith("ws-1", "p1", { icon: "🚀" }),
    );
  });

  it("offers Add icon for pages without one, and the page menu for editors", async () => {
    api.getPage.mockResolvedValue(page({ icon: null }));
    renderView();
    expect(await screen.findByRole("button", { name: "Add icon" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Page actions" }));
    expect(await screen.findByRole("menuitem", { name: "Move to…" })).toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: "Archive" })).toBeInTheDocument();
  });

  it("shows no icon picker or page menu to viewers", async () => {
    api.getPage.mockResolvedValue(page({ can_edit: false }));
    renderView();
    await screen.findByRole("heading", { level: 1, name: "Roadmap" });
    expect(screen.queryByRole("button", { name: "Change page icon" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Page actions" })).not.toBeInTheDocument();
    expect(screen.getByTestId("title-save-status")).toHaveTextContent("View only");
  });
});
