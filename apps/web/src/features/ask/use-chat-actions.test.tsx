import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { Capabilities } from "@/lib/api/capabilities";
import { ApiError } from "@/lib/api/errors";

const api = vi.hoisted(() => ({
  createCapture: vi.fn(),
  uploadCaptureFile: vi.fn(),
  createAgentRun: vi.fn(),
  recordConversationAction: vi.fn(),
  role: "editor" as "owner" | "editor" | "viewer",
}));
vi.mock("@/lib/api/captures", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api/captures")>()),
  createCapture: api.createCapture,
  uploadCaptureFile: api.uploadCaptureFile,
}));
vi.mock("@/lib/api/agents", () => ({
  createAgentRun: api.createAgentRun,
  newIdempotencyKey: () => `key-${api.createAgentRun.mock.calls.length}`,
}));
vi.mock("@/lib/api/ask", () => ({ recordConversationAction: api.recordConversationAction }));
vi.mock("../workspace/use-workspace", () => ({
  useWorkspaceScope: () => ({ userId: "u", workspaceId: "w", role: api.role }),
  canEditRole: (role: string) => role !== "viewer",
}));

import { actionBlocker, useChatActions, VIEWER_REASON } from "./use-chat-actions";

const PAGE = "22222222-2222-4222-8222-222222222222";
const RUN = "33333333-3333-4333-8333-333333333333";
const NEW_CONVERSATION = "44444444-4444-4444-8444-444444444444";
const ok = { available: true, reason: null, code: null, setup: null };
const caps: Capabilities = {
  ask: ok,
  delegate: ok,
  capture: ok,
  voice: ok,
  semantic_search: ok,
  mcp_server: ok,
};

function setup(conversationId: string | null, capabilities: Capabilities | undefined = caps) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const invalidate = vi.spyOn(client, "invalidateQueries");
  const onConversation = vi.fn();
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  const hook = renderHook(() => useChatActions({ conversationId, capabilities, onConversation }), {
    wrapper,
  });
  return { hook, invalidate, onConversation };
}

beforeEach(() => {
  vi.clearAllMocks();
  api.role = "editor";
  api.createCapture.mockResolvedValue({
    page_id: PAGE,
    title: "Launch",
    origin: "capture",
    block_count: 1,
    created_at: "",
  });
  api.uploadCaptureFile.mockResolvedValue({
    page_id: PAGE,
    title: "Report",
    origin: "import",
    block_count: 3,
    created_at: "",
    file_type: "pdf",
    truncated: false,
  });
  api.createAgentRun.mockResolvedValue({ id: RUN });
  api.recordConversationAction.mockResolvedValue({ conversation_id: NEW_CONVERSATION });
});

describe("useChatActions", () => {
  it("saves a page, records it in a new conversation and opens that conversation", async () => {
    const { hook, invalidate, onConversation } = setup(null);
    let result = false;
    await act(async () => {
      result = await hook.result.current.saveText("Launch moved", "Save: Launch moved");
    });
    expect(result).toBe(true);
    expect(api.createCapture).toHaveBeenCalledWith("w", {
      content: "Launch moved",
      format: "text",
      source: "note",
    });
    expect(api.recordConversationAction).toHaveBeenCalledWith("w", {
      conversationId: null,
      text: "Save: Launch moved",
      action: "capture",
      pageId: PAGE,
    });
    expect(onConversation).toHaveBeenCalledWith(NEW_CONVERSATION);
    const keys = invalidate.mock.calls.map((call) => JSON.stringify(call[0]?.queryKey));
    expect(keys).toContain(JSON.stringify(["user", "u", "workspace", "w", "pages"]));
    expect(keys).toContain(JSON.stringify(["user", "u", "workspace", "w", "conversations"]));
    expect(keys).toContain(
      JSON.stringify(["user", "u", "workspace", "w", "conversations", "detail", NEW_CONVERSATION]),
    );
  });

  it("starts a task in the current conversation with the routed workflow", async () => {
    api.recordConversationAction.mockResolvedValue({ conversation_id: NEW_CONVERSATION });
    const { hook, onConversation } = setup(NEW_CONVERSATION);
    await act(async () => {
      await hook.result.current.startTask(
        "Update the project page with these findings.",
        "Update the project page with these findings.\n\nContext…",
      );
    });
    expect(api.createAgentRun).toHaveBeenCalledWith("w", {
      request: "Update the project page with these findings.\n\nContext…",
      idempotencyKey: "key-0",
      workflow: "delegate",
      conversationId: NEW_CONVERSATION,
    });
    expect(api.recordConversationAction).toHaveBeenCalledWith("w", {
      conversationId: NEW_CONVERSATION,
      text: "Update the project page with these findings.",
      action: "task",
      runId: RUN,
    });
    expect(onConversation).not.toHaveBeenCalled();
  });

  it("passes on what speech recognition heard when the user corrected it", async () => {
    const { hook } = setup(NEW_CONVERSATION);
    await act(async () => {
      await hook.result.current.saveText("call Anna", "Save: call Anna", "Save: call Ana");
      await hook.result.current.startTask(
        "Delete my notes about pricing",
        "Delete my notes about pricing",
        "Delete my notes about pricing.",
      );
    });
    expect(api.recordConversationAction).toHaveBeenNthCalledWith(1, "w", {
      conversationId: NEW_CONVERSATION,
      text: "Save: call Anna",
      originalText: "Save: call Ana",
      action: "capture",
      pageId: PAGE,
    });
    expect(api.recordConversationAction).toHaveBeenNthCalledWith(2, "w", {
      conversationId: NEW_CONVERSATION,
      text: "Delete my notes about pricing",
      originalText: "Delete my notes about pricing.",
      action: "task",
      runId: RUN,
    });
  });

  it("reuses the idempotency key when the same task is resent after a failure", async () => {
    api.createAgentRun.mockRejectedValueOnce(new ApiError("down", "network"));
    const { hook } = setup(null);
    await act(async () => {
      await hook.result.current.startTask("Create a page for X", "Create a page for X");
    });
    expect(hook.result.current.error).toBe(
      "Can't reach Devasya. Check your connection and try again.",
    );
    await act(async () => {
      await hook.result.current.startTask("Create a page for X", "Create a page for X");
    });
    const keys = api.createAgentRun.mock.calls.map((call) => call[1].idempotencyKey);
    expect(keys[0]).toBe(keys[1]);
  });

  it("records an attached file as 'Attached <name>'", async () => {
    const { hook } = setup(null);
    const file = new File(["# Plan\n\n- one"], "plan.md", { type: "text/markdown" });
    await act(async () => {
      await hook.result.current.attachFile(file);
    });
    expect(api.createCapture).toHaveBeenCalledWith(
      "w",
      expect.objectContaining({ source: "file", file_name: "plan.md", title: "plan" }),
    );
    expect(api.recordConversationAction).toHaveBeenCalledWith(
      "w",
      expect.objectContaining({ text: "Attached plan.md", action: "capture" }),
    );
  });

  it("explains an unsupported file without calling the server", async () => {
    const { hook } = setup(null);
    await act(async () => {
      await hook.result.current.attachFile(new File(["x"], "photo.png"));
    });
    expect(api.createCapture).not.toHaveBeenCalled();
    expect(api.uploadCaptureFile).not.toHaveBeenCalled();
    expect(hook.result.current.error).toMatch(/This file type can't be imported\. Use PDF/);
  });

  it.each(["report.pdf", "memo.docx", "data.csv", "page.html", "page.htm"])(
    "uploads %s to the server and records it as 'Attached <name>'",
    async (name) => {
      const { hook } = setup(null);
      const file = new File(["%PDF-1.4 bytes"], name);
      let result = false;
      await act(async () => {
        result = await hook.result.current.attachFile(file);
      });
      expect(result).toBe(true);
      expect(api.uploadCaptureFile).toHaveBeenCalledWith("w", file);
      expect(api.createCapture).not.toHaveBeenCalled();
      expect(api.recordConversationAction).toHaveBeenCalledWith(
        "w",
        expect.objectContaining({ text: `Attached ${name}`, action: "capture", pageId: PAGE }),
      );
    },
  );

  it("notes in the conversation when a long document was shortened", async () => {
    api.uploadCaptureFile.mockResolvedValueOnce({
      page_id: PAGE,
      title: "Big",
      origin: "import",
      block_count: 500,
      created_at: "",
      file_type: "pdf",
      truncated: true,
    });
    const { hook } = setup(null);
    await act(async () => {
      await hook.result.current.attachFile(new File(["%PDF-"], "big.pdf"));
    });
    expect(api.recordConversationAction).toHaveBeenCalledWith(
      "w",
      expect.objectContaining({
        text: "Attached big.pdf (long file: only the first part was saved)",
      }),
    );
  });

  it.each([
    [413, "file_too_large", "This file is larger than 10 MB. Split it into smaller files."],
    [
      422,
      "no_text_found",
      "This PDF has no selectable text, so there is nothing to import. It may be a scanned image; scanned PDFs aren't supported yet.",
    ],
    [415, "unsupported_file_type", "This file type can't be imported. Use PDF, Word."],
  ])("shows the server's plain reason for a failed upload (%s %s)", async (status, code, msg) => {
    api.uploadCaptureFile.mockRejectedValueOnce(
      new ApiError(msg, status === 422 ? "validation" : "http", { status, code }),
    );
    const { hook } = setup(null);
    let result = true;
    await act(async () => {
      result = await hook.result.current.attachFile(new File(["%PDF-"], "scan.pdf"));
    });
    expect(result).toBe(false);
    expect(hook.result.current.error).toBe(msg);
    expect(api.recordConversationAction).not.toHaveBeenCalled();
  });

  it("refuses a document over 10 MB before uploading it", async () => {
    const { hook } = setup(null);
    const big = new File(["x"], "huge.pdf");
    Object.defineProperty(big, "size", { value: 10 * 1024 * 1024 + 1 });
    await act(async () => {
      await hook.result.current.attachFile(big);
    });
    expect(api.uploadCaptureFile).not.toHaveBeenCalled();
    expect(hook.result.current.error).toBe(
      "That file is larger than 10 MB. Split it into smaller files.",
    );
  });

  it("blocks viewers from uploading documents", async () => {
    api.role = "viewer";
    const { hook } = setup(null);
    await act(async () => {
      await hook.result.current.attachFile(new File(["%PDF-"], "report.pdf"));
    });
    expect(hook.result.current.error).toBe(VIEWER_REASON);
    expect(api.uploadCaptureFile).not.toHaveBeenCalled();
  });

  it("blocks viewers and unavailable capabilities with a plain reason", async () => {
    api.role = "viewer";
    const { hook } = setup(null);
    await act(async () => {
      await hook.result.current.saveText("x", "save: x");
    });
    expect(hook.result.current.error).toBe(VIEWER_REASON);
    expect(api.createCapture).not.toHaveBeenCalled();

    // A viewer's task starts (read-only on the server).
    await act(async () => {
      await hook.result.current.startTask("Summarise the roadmap", "Summarise the roadmap");
    });
    expect(api.createAgentRun).toHaveBeenCalledTimes(1);
    api.createAgentRun.mockClear();

    api.role = "editor";
    const blocked = setup(null, {
      ...caps,
      delegate: {
        available: false,
        reason: "Tasks aren't set up here.",
        code: "x",
        setup: "SET_X",
      },
    });
    await act(async () => {
      await blocked.hook.result.current.startTask("Create a page", "Create a page");
    });
    expect(blocked.hook.result.current.error).toBe("Tasks aren't set up here.");
    expect(api.createAgentRun).not.toHaveBeenCalled();
  });

  it("shows the server's reason when capture is unavailable", async () => {
    api.createCapture.mockRejectedValue(
      new ApiError("Saving pages needs the document service.", "http", {
        status: 503,
        code: "capture_unavailable",
      }),
    );
    const { hook } = setup(null);
    await act(async () => {
      await hook.result.current.saveText("x", "save: x");
    });
    expect(hook.result.current.error).toBe("Saving pages needs the document service.");
  });

  it("clips the user's words to what the server keeps", async () => {
    const { hook } = setup(null);
    await act(async () => {
      await hook.result.current.saveText("y", `save: ${"y".repeat(5000)}`);
    });
    const text = api.recordConversationAction.mock.calls[0]![1].text as string;
    expect(text.length).toBeLessThanOrEqual(2000);
  });
});

describe("actionBlocker", () => {
  it("never blocks while capabilities are unknown", () => {
    expect(actionBlocker("capture", "editor", undefined)).toBeNull();
    expect(actionBlocker("capture", "viewer", undefined)).toBe(VIEWER_REASON);
    // Viewers start read-only tasks; the server withholds every proposing tool (G3).
    expect(actionBlocker("delegate", "viewer", undefined)).toBeNull();
  });
});
