import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api/errors";

const captures = vi.hoisted(() => ({ createCapture: vi.fn() }));
vi.mock("@/lib/api/captures", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api/captures")>()),
  createCapture: captures.createCapture,
}));
const endpoints = vi.hoisted(() => ({ listRecentPages: vi.fn() }));
vi.mock("@/lib/api/endpoints", () => endpoints);
const caps = vi.hoisted(() => ({ getCapabilities: vi.fn() }));
vi.mock("@/lib/api/capabilities", () => caps);
vi.mock("@/features/auth/session-provider", () => ({
  useSessionUser: () => ({ id: "u1", email: null, displayName: null, avatarUrl: null }),
}));
vi.mock("@/features/workspace/workspace-provider", () => ({
  useWorkspaceState: () => ({
    status: "ready",
    workspace: { id: "ws-1", role: "editor", name: "Personal", is_sample: false },
    workspaces: [],
    profile: {},
    selectWorkspace: () => undefined,
  }),
}));

import { InboxView } from "./inbox-view";

interface Cap {
  available: boolean;
  reason: string | null;
  code: string | null;
}
const ok: Cap = { available: true, reason: null, code: null };
const allCaps = (capture: Cap = ok) => ({
  ask: ok,
  delegate: ok,
  capture,
  voice: ok,
  semantic_search: ok,
  mcp_server: ok,
});

function renderView() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <InboxView />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  caps.getCapabilities.mockResolvedValue(allCaps());
  endpoints.listRecentPages.mockResolvedValue([]);
});

describe("InboxView (Capture)", () => {
  it("explains capture and shows an honest empty list", async () => {
    renderView();
    expect(screen.getByRole("heading", { level: 1, name: "Capture" })).toBeInTheDocument();
    expect(
      screen.getByText(
        "Quick notes and imported files become pages you can search, ask about and organise.",
      ),
    ).toBeInTheDocument();
    expect(
      await screen.findByRole("heading", { name: "Nothing captured yet" }),
    ).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/\bM[1-9]\b|Coming in|Planned for/);
  });

  it("lists captured and imported pages newest first", async () => {
    endpoints.listRecentPages.mockImplementation(async (_ws: string, opts: { origin?: string }) =>
      opts.origin === "capture"
        ? [page("p1", "Old note", "capture", "2026-01-01T00:00:00Z")]
        : [page("p2", "Imported spec", "import", "2026-02-01T00:00:00Z")],
    );
    renderView();
    const list = await screen.findByRole("list", { name: "Captured pages" });
    const links = list.querySelectorAll("a");
    expect(links[0]).toHaveAttribute("href", "/pages/p2");
    expect(links[0]).toHaveTextContent("Imported");
    expect(links[1]).toHaveAttribute("href", "/pages/p1");
    expect(endpoints.listRecentPages).toHaveBeenCalledWith(
      "ws-1",
      { origin: "capture", limit: 20 },
      expect.anything(),
    );
  });

  it("sends title and Markdown format, then confirms with a link", async () => {
    captures.createCapture.mockResolvedValue({
      page_id: "33333333-3333-4333-8333-333333333333",
      title: "Standup",
      origin: "capture",
      block_count: 2,
      created_at: "2026-01-01T00:00:00Z",
    });
    renderView();
    await userEvent.type(screen.getByRole("textbox", { name: /Title/ }), "Standup");
    await userEvent.type(screen.getByRole("textbox", { name: "Note" }), "- shipped search");
    expect(screen.getByRole("checkbox", { name: "Markdown" })).toBeChecked();
    await userEvent.click(screen.getByTestId("capture-submit"));
    await waitFor(() =>
      expect(captures.createCapture).toHaveBeenCalledWith("ws-1", {
        content: "- shipped search",
        title: "Standup",
        format: "markdown",
        source: "note",
      }),
    );
    expect(await screen.findByTestId("capture-saved")).toHaveTextContent("Standup");
    expect(screen.getByRole("link", { name: "Open page" })).toHaveAttribute(
      "href",
      "/pages/33333333-3333-4333-8333-333333333333",
    );
  });

  it.each([
    [
      new ApiError("Capture needs the document service.", "http", {
        status: 503,
        code: "capture_unavailable",
      }),
      "Capture needs the document service.",
    ],
    [
      new ApiError("bad", "validation", { status: 422, code: "invalid_content" }),
      "This content can't be captured",
    ],
    [new ApiError("no", "forbidden", { status: 403 }), "view-only access"],
    [new ApiError("down", "network"), "Can't reach Devasya"],
  ])("shows a clear error and no success (%#)", async (error, message) => {
    captures.createCapture.mockRejectedValue(error);
    renderView();
    await userEvent.type(screen.getByRole("textbox", { name: "Note" }), "plain note");
    await userEvent.click(screen.getByTestId("capture-submit"));
    expect(await screen.findByTestId("capture-error")).toHaveTextContent(message);
    expect(screen.queryByTestId("capture-saved")).not.toBeInTheDocument();
  });

  it("disables capture with the server's reason when unavailable", async () => {
    caps.getCapabilities.mockResolvedValue(
      allCaps({ available: false, reason: "The document service is not configured.", code: "x" }),
    );
    renderView();
    expect(await screen.findByTestId("capture-unavailable")).toHaveTextContent(
      "The document service is not configured.",
    );
    await userEvent.type(screen.getByRole("textbox", { name: "Note" }), "note");
    expect(screen.getByTestId("capture-submit")).toBeDisabled();
    expect(screen.getByRole("button", { name: "Import file" })).toBeDisabled();
  });

  it("rejects files over 1 MB without uploading", async () => {
    renderView();
    const big = new File(["x".repeat(1024 * 1024 + 1)], "big.md", { type: "text/markdown" });
    await userEvent.upload(screen.getByTestId("capture-file"), big);
    expect(await screen.findByTestId("capture-error")).toHaveTextContent("larger than 1 MB");
    expect(captures.createCapture).not.toHaveBeenCalled();
  });
});

function page(id: string, title: string, origin: string, created_at: string) {
  return {
    id,
    workspace_id: "ws-1",
    parent_page_id: null,
    title,
    icon: null,
    origin,
    created_at,
    updated_at: created_at,
  };
}
