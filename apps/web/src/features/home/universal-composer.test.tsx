import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { TooltipProvider } from "@devasya/ui/components/tooltip";

import { ApiError } from "@/lib/api/errors";

const captures = vi.hoisted(() => ({ createCapture: vi.fn() }));
vi.mock("@/lib/api/captures", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api/captures")>()),
  createCapture: captures.createCapture,
}));
const agents = vi.hoisted(() => ({
  createAgentRun: vi.fn(),
  listAgentRuns: vi.fn(),
  getAgentRun: vi.fn(),
  cancelAgentRun: vi.fn(),
  retryAgentRun: vi.fn(),
  streamRunEvents: vi.fn(),
  newIdempotencyKey: () => "web-key",
}));
vi.mock("@/lib/api/agents", () => agents);
const caps = vi.hoisted(() => ({ getCapabilities: vi.fn() }));
vi.mock("@/lib/api/capabilities", () => caps);
const push = vi.hoisted(() => vi.fn());
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));
vi.mock("@/features/auth/session-provider", () => ({
  useSessionUser: () => ({ id: "u1", email: null, displayName: null, avatarUrl: null }),
}));
const role = vi.hoisted(() => ({ value: "owner" as "owner" | "editor" | "viewer" }));
vi.mock("@/features/workspace/workspace-provider", () => ({
  useWorkspaceState: () => ({
    status: "ready",
    workspace: { id: "ws-1", role: role.value, name: "Personal", is_sample: false },
    workspaces: [],
    profile: {},
    selectWorkspace: () => undefined,
  }),
}));

import { UniversalComposer } from "./universal-composer";

const available = { available: true, reason: null, code: null };
function capabilities(overrides: Record<string, unknown> = {}) {
  return {
    ask: available,
    delegate: available,
    capture: available,
    voice: {
      available: false,
      reason: "Voice is turned off on this server.",
      code: "voice_disabled",
    },
    semantic_search: available,
    mcp_server: available,
    ...overrides,
  };
}

function renderComposer(ui: ReactNode = <UniversalComposer />) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <TooltipProvider>{ui}</TooltipProvider>
    </QueryClientProvider>,
  );
}

const textbox = () => screen.getByRole("textbox", { name: "What's on your mind?" });

beforeEach(() => {
  vi.clearAllMocks();
  role.value = "owner";
  caps.getCapabilities.mockResolvedValue(capabilities());
});

describe("UniversalComposer", () => {
  it("shows the inferred intent and lets an explicit choice win", async () => {
    renderComposer();
    await userEvent.type(textbox(), "What changed in the roadmap?");
    expect(screen.getByRole("button", { name: "Ask", pressed: true })).toBeInTheDocument();
    expect(screen.getByTestId("composer-intent")).toHaveTextContent("Looks like Ask");
    await userEvent.click(screen.getByRole("button", { name: "Capture", pressed: false }));
    expect(screen.getByRole("button", { name: "Capture", pressed: true })).toBeInTheDocument();
    await userEvent.type(textbox(), " more");
    expect(screen.getByRole("button", { name: "Capture", pressed: true })).toBeInTheDocument();
    expect(screen.getByTestId("composer-intent")).toHaveTextContent("You chose Capture");
  });

  it("sends questions to Ask with ?q=", async () => {
    renderComposer();
    await userEvent.type(textbox(), "Who owns pricing?");
    await userEvent.click(screen.getByTestId("composer-submit"));
    expect(push).toHaveBeenCalledWith("/ask?q=Who%20owns%20pricing%3F");
  });

  it("captures a note and links to the new page", async () => {
    captures.createCapture.mockResolvedValue({
      page_id: "11111111-1111-4111-8111-111111111111",
      title: "Met Ana",
      origin: "capture",
      block_count: 1,
      created_at: "2026-01-01T00:00:00Z",
    });
    renderComposer();
    await userEvent.type(textbox(), "Met Ana about the launch");
    fireEvent.keyDown(textbox(), { key: "Enter", ctrlKey: true });
    await waitFor(() =>
      expect(captures.createCapture).toHaveBeenCalledWith("ws-1", {
        content: "Met Ana about the launch",
        format: "text",
        source: "note",
      }),
    );
    expect(await screen.findByRole("status")).toHaveTextContent("Saved as a new page: Met Ana");
    expect(screen.getByRole("link", { name: "Open page" })).toHaveAttribute(
      "href",
      "/pages/11111111-1111-4111-8111-111111111111",
    );
  });

  it("shows the server's message when capture is unavailable (503)", async () => {
    captures.createCapture.mockRejectedValue(
      new ApiError("Capture needs the document service, which is not configured.", "http", {
        status: 503,
        code: "capture_unavailable",
      }),
    );
    renderComposer();
    await userEvent.type(textbox(), "A plain note");
    await userEvent.click(screen.getByTestId("composer-submit"));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Capture needs the document service, which is not configured.",
    );
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("routes a task, explains it and opens the run", async () => {
    agents.createAgentRun.mockResolvedValue({ id: "run-1" });
    renderComposer();
    await userEvent.type(textbox(), "Add a follow-up list to the Roadmap page");
    expect(screen.getByRole("button", { name: "Delegate", pressed: true })).toBeInTheDocument();
    expect(screen.getByTestId("composer-route")).toHaveTextContent("Devasya will");
    await userEvent.click(screen.getByTestId("composer-submit"));
    await waitFor(() =>
      expect(agents.createAgentRun).toHaveBeenCalledWith("ws-1", {
        request: "Add a follow-up list to the Roadmap page",
        idempotencyKey: "web-key",
        workflow: "delegate",
      }),
    );
    await waitFor(() => expect(push).toHaveBeenCalledWith("/delegate/runs/run-1"));
  });

  it("disables unavailable intents and shows the reason", async () => {
    caps.getCapabilities.mockResolvedValue(
      capabilities({
        delegate: { available: false, reason: "No language model is configured.", code: "llm" },
      }),
    );
    renderComposer();
    await waitFor(() => expect(screen.getByRole("button", { name: "Delegate" })).toBeDisabled());
    await userEvent.type(textbox(), "Add a list to Roadmap");
    expect(screen.getByTestId("composer-reason")).toHaveTextContent(
      "No language model is configured.",
    );
    expect(screen.getByTestId("composer-submit")).toBeDisabled();
    expect(
      screen.getByRole("button", { name: /Voice unavailable: Voice is turned off/ }),
    ).toBeInTheDocument();
  });

  it("links the mic to Talk when voice is available", async () => {
    caps.getCapabilities.mockResolvedValue(capabilities({ voice: available }));
    renderComposer();
    expect(await screen.findByRole("link", { name: "Talk to your workspace" })).toHaveAttribute(
      "href",
      "/talk",
    );
  });

  it("imports Markdown files as captures and rejects other types", async () => {
    captures.createCapture.mockResolvedValue({
      page_id: "22222222-2222-4222-8222-222222222222",
      title: "notes",
      origin: "import",
      block_count: 2,
      created_at: "2026-01-01T00:00:00Z",
    });
    renderComposer();
    const input = screen.getByTestId("composer-file");
    await userEvent.upload(
      input,
      new File(["# Notes\n- a"], "notes.md", { type: "text/markdown" }),
    );
    await waitFor(() =>
      expect(captures.createCapture).toHaveBeenCalledWith("ws-1", {
        content: "# Notes\n- a",
        title: "notes",
        format: "markdown",
        source: "file",
        file_name: "notes.md",
      }),
    );
    captures.createCapture.mockClear();
    fireEvent.change(input, {
      target: { files: [new File(["%PDF"], "report.pdf", { type: "application/pdf" })] },
    });
    expect(await screen.findByRole("alert")).toHaveTextContent("Only text and Markdown files");
    expect(captures.createCapture).not.toHaveBeenCalled();
  });

  it("keeps Ask available to viewers but not Capture or Delegate", async () => {
    role.value = "viewer";
    renderComposer();
    expect(screen.getByRole("button", { name: "Capture" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Delegate" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Ask" })).toBeEnabled();
  });
});
