import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { IDLE } from "./stream-state";

const replace = vi.fn();
const send = vi.fn();
const reset = vi.fn();
const nav = { params: new URLSearchParams() };
const state = {
  capabilities: { data: undefined as unknown, isFetched: true },
  pages: { data: [] as unknown[] | undefined },
};

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace, push: vi.fn() }),
  useSearchParams: () => nav.params,
  useSelectedLayoutSegment: () => null,
}));
vi.mock("../workspace/workspace-provider", () => ({
  useWorkspaceState: () => ({ status: "ready", workspace: { id: "w", role: "editor" } }),
}));
vi.mock("../workspace/use-capabilities", () => ({ useCapabilities: () => state.capabilities }));
vi.mock("../pages/use-pages", () => ({ usePageChildren: () => state.pages }));
vi.mock("./use-ask-controller", () => ({
  ASK_MAX_QUESTION_CHARS: 2000,
  useAskController: () => ({ state: IDLE, graphs: {}, send, stop: vi.fn(), reset }),
}));
vi.mock("./thread", () => ({ Thread: () => <div data-testid="thread" /> }));
vi.mock("./conversation-list", () => ({ ConversationList: () => null }));

import { AskWorkspace } from "./ask-workspace";

const available = { available: true, reason: null, code: null };

function caps(ask: { available: boolean; reason: string | null; code: string | null }) {
  return {
    ask,
    delegate: available,
    capture: available,
    voice: available,
    semantic_search: available,
    mcp_server: available,
  };
}

beforeEach(() => {
  replace.mockClear();
  send.mockClear();
  reset.mockClear();
  nav.params = new URLSearchParams();
  state.capabilities = { data: caps(available), isFetched: true };
  state.pages = { data: [{ id: "p" }] };
});

describe("AskWorkspace", () => {
  it("asks the ?q= question once in a new conversation and strips the parameter", () => {
    nav.params = new URLSearchParams("q=When does Atlas launch?");
    const { rerender } = render(<AskWorkspace>{null}</AskWorkspace>);
    rerender(<AskWorkspace>{null}</AskWorkspace>);
    rerender(<AskWorkspace>{null}</AskWorkspace>);
    expect(send).toHaveBeenCalledTimes(1);
    expect(send).toHaveBeenCalledWith("When does Atlas launch?", null, null);
    expect(replace).toHaveBeenCalledWith("/ask", { scroll: false });
  });

  it("does not auto-ask when Ask is unavailable, and shows the reason instead of the composer", () => {
    nav.params = new URLSearchParams("q=hello");
    state.capabilities = {
      data: caps({
        available: false,
        reason: "No language model is configured.",
        code: "llm_not_configured",
      }),
      isFetched: true,
    };
    render(<AskWorkspace>{null}</AskWorkspace>);
    expect(send).not.toHaveBeenCalled();
    expect(screen.getByTestId("ask-unavailable")).toHaveTextContent(
      "No language model is configured.",
    );
    expect(screen.queryByRole("textbox", { name: "Your question" })).toBeNull();
  });

  it("waits for capabilities before auto-asking", () => {
    nav.params = new URLSearchParams("q=hello");
    state.capabilities = { data: undefined, isFetched: false };
    render(<AskWorkspace>{null}</AskWorkspace>);
    expect(send).not.toHaveBeenCalled();
  });

  it("guides an empty workspace but still allows asking", () => {
    state.pages = { data: [] };
    render(<AskWorkspace>{null}</AskWorkspace>);
    expect(screen.getByTestId("ask-empty-workspace")).toHaveTextContent(
      "Ask answers from your pages. Add a page or capture a note first.",
    );
    expect(screen.getByRole("link", { name: "Go to Pages" })).toHaveAttribute("href", "/pages");
    expect(screen.getByRole("link", { name: "Capture a note" })).toHaveAttribute("href", "/inbox");
    expect(screen.getByRole("textbox", { name: "Your question" })).toBeInTheDocument();
  });

  it("hides the knowledge-graph option behind an Options disclosure", () => {
    render(<AskWorkspace>{null}</AskWorkspace>);
    const toggle = screen.getByTestId("ask-use-graph");
    expect(toggle.closest("details")).not.toHaveAttribute("open");
    expect(screen.getByText("Options").tagName).toBe("SUMMARY");
  });
});
