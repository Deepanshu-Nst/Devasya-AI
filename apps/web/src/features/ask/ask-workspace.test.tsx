import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { TooltipProvider } from "@devasya/ui/components/tooltip";

import type { Message } from "@/lib/api/ask-schemas";

import { INITIAL_TALK_STATE } from "../talk/state";
import { IDLE } from "./stream-state";

const replace = vi.fn();
const send = vi.fn();
const reset = vi.fn();
const nav = { params: new URLSearchParams(), segment: null as string | null };
const actions = {
  saveText: vi.fn(async () => true),
  startTask: vi.fn(async () => true),
  attachFile: vi.fn(async () => true),
  setError: vi.fn(),
  clearError: vi.fn(),
};
const state = {
  capabilities: { data: undefined as unknown, isFetched: true, isError: false },
  pending: { data: { items: [] as unknown[], next_cursor: null as string | null } },
  displayName: "Asha Rao" as string | null,
  messages: [] as Message[],
};

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace, push: vi.fn() }),
  useSearchParams: () => nav.params,
  useSelectedLayoutSegment: () => nav.segment,
}));
vi.mock("../auth/session-provider", () => ({
  useSessionUser: () => ({ id: "u", email: null, displayName: null, avatarUrl: null }),
}));
vi.mock("../workspace/workspace-provider", () => ({
  useWorkspaceState: () => ({
    status: "ready",
    workspace: { id: "w", role: "editor" },
    profile: { display_name: state.displayName },
  }),
}));
vi.mock("../workspace/use-workspace", () => ({
  useWorkspaceScope: () => ({ userId: "u", workspaceId: "w", role: "editor" }),
  canEditRole: (role: string) => role !== "viewer",
}));
vi.mock("../workspace/use-capabilities", () => ({ useCapabilities: () => state.capabilities }));
vi.mock("../changesets/use-changesets", () => ({ useChangesetList: () => state.pending }));
vi.mock("./use-conversations", () => ({
  useConversation: () => ({ data: { messages: state.messages } }),
}));
const controllerArgs = vi.hoisted(() => ({
  getOptions: null as null | (() => import("./use-ask-controller").AskOptions),
}));
vi.mock("./use-ask-controller", () => ({
  ASK_MAX_QUESTION_CHARS: 2000,
  useAskController: (
    _onConversation: unknown,
    getOptions: () => import("./use-ask-controller").AskOptions,
  ) => {
    controllerArgs.getOptions = getOptions;
    return { state: IDLE, graphs: {}, send, stop: vi.fn(), reset };
  },
}));
vi.mock("./use-chat-actions", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./use-chat-actions")>()),
  useChatActions: () => ({ ...actions, error: null, pending: false }),
}));
const voiceArgs = vi.hoisted(() => ({
  current: null as null | {
    onAction: import("./use-chat-voice").VoiceActionHandler;
    lastAnswer: string | null;
  },
}));
vi.mock("./use-chat-voice", () => ({
  useChatVoice: (args: NonNullable<typeof voiceArgs.current>) => {
    voiceArgs.current = args;
    return {
      pending: null,
      confirm: vi.fn(),
      answerInstead: vi.fn(),
      cancel: vi.fn(),
      state: INITIAL_TALK_STATE,
      open: false,
      start: vi.fn(),
      end: vi.fn(),
      stopSpeaking: vi.fn(),
      problem: null,
    };
  },
}));
vi.mock("./thread", () => ({ Thread: () => <div data-testid="thread" /> }));

import { AskWorkspace, greeting, lastAnswerOf } from "./ask-workspace";
import { PREFERENCES_STORAGE_KEY } from "./preferences";

const available = { available: true, reason: null, code: null, setup: null };
const CONVERSATION = "11111111-1111-4111-8111-111111111111";

function caps(ask: { available: boolean; reason: string | null; code: string | null }) {
  return {
    ask: { ...ask, setup: null },
    delegate: available,
    capture: available,
    voice: { available: false, reason: "No speech service is configured.", code: "x", setup: null },
    semantic_search: available,
    mcp_server: available,
  };
}

function renderChat() {
  return render(
    <TooltipProvider>
      <AskWorkspace>{null}</AskWorkspace>
    </TooltipProvider>,
  );
}

function answer(content: string, patch: Partial<Message> = {}): Message {
  return {
    id: crypto.randomUUID(),
    role: "assistant",
    content,
    status: "completed",
    error_code: null,
    created_at: "",
    completed_at: null,
    citations: [],
    metadata: {},
    ...patch,
  };
}

beforeEach(() => {
  vi.clearAllMocks();
  nav.params = new URLSearchParams();
  nav.segment = null;
  state.capabilities = { data: caps(available), isFetched: true, isError: false };
  state.pending = { data: { items: [], next_cursor: null } };
  state.displayName = "Asha Rao";
  state.messages = [];
  localStorage.clear();
});

describe("AskWorkspace landing", () => {
  it("greets by first name and offers one composer and starter suggestions", () => {
    renderChat();
    expect(screen.getByTestId("ask-landing")).toBeInTheDocument();
    expect(screen.getByTestId("ask-greeting")).toHaveTextContent(
      /^(Good (morning|afternoon|evening)|Hello), Asha$/,
    );
    expect(screen.getByText("What can I help with?")).toBeInTheDocument();
    expect(screen.getAllByTestId("chat-composer")).toHaveLength(1);
    expect(screen.getAllByTestId("starter-suggestion").length).toBeGreaterThanOrEqual(3);
    expect(screen.queryByTestId("ask-use-graph")).toBeNull();
    expect(screen.queryByTestId("thread")).toBeNull();
    expect(document.body.textContent).not.toMatch(
      /agent|workflow|knowledge graph|MCP|coming soon/i,
    );
  });

  it("fills the composer from a suggestion", async () => {
    renderChat();
    await userEvent.click(screen.getByRole("button", { name: "Save a note" }));
    expect(screen.getByTestId("composer-input")).toHaveValue("Save: ");
  });

  it("shows one quiet line when changes wait for review", () => {
    state.pending = { data: { items: [{}, {}], next_cursor: null } };
    renderChat();
    const link = screen.getByTestId("pending-review");
    expect(link).toHaveTextContent("2 changes waiting for review");
    expect(link).toHaveAttribute("href", "/review");
  });

  it("hides the review line when nothing waits", () => {
    renderChat();
    expect(screen.queryByTestId("pending-review")).toBeNull();
  });

  it("asks a typed question in a new conversation", async () => {
    renderChat();
    await userEvent.type(screen.getByTestId("composer-input"), "What is RL?{Enter}");
    expect(send).toHaveBeenCalledWith("What is RL?", null);
  });

  it("routes a save to the capture action", async () => {
    renderChat();
    await userEvent.type(screen.getByTestId("composer-input"), "note: buy tea{Enter}");
    expect(actions.saveText).toHaveBeenCalledWith("buy tea", "note: buy tea");
    expect(send).not.toHaveBeenCalled();
  });

  it("runs a confirmed spoken save or task and keeps what was heard if corrected", async () => {
    renderChat();
    const onAction = voiceArgs.current!.onAction;
    await expect(
      onAction(
        { kind: "capture", content: "call Anna", useLastAnswer: false },
        "save: call Anna",
        "save: call Ana",
      ),
    ).resolves.toBe("saved");
    expect(actions.saveText).toHaveBeenCalledWith("call Anna", "save: call Anna", "save: call Ana");
    await expect(
      onAction(
        { kind: "task", request: "Create a page for X" },
        "Create a page for X",
        "Create a page for X",
      ),
    ).resolves.toBe("task_started");
    expect(actions.startTask).toHaveBeenCalledWith(
      "Create a page for X",
      "Create a page for X",
      undefined,
    );
    await expect(
      onAction({ kind: "capture", content: "", useLastAnswer: true }, "save this", "save this"),
    ).resolves.toBe("failed");
    expect(actions.setError).toHaveBeenCalledWith("There's nothing to save yet.");
  });

  it("disables the mic with the reason when voice isn't set up", () => {
    renderChat();
    expect(screen.getByTestId("composer-mic")).toHaveAttribute("aria-disabled", "true");
  });
});

describe("AskWorkspace conversation", () => {
  it("shows the thread and composer for an open conversation", () => {
    nav.segment = CONVERSATION;
    renderChat();
    expect(screen.getByTestId("thread")).toBeInTheDocument();
    expect(screen.queryByTestId("ask-landing")).toBeNull();
    expect(screen.getByTestId("chat-composer")).toBeInTheDocument();
  });

  it("saves the last answer of the conversation for 'Save this as a page.'", async () => {
    nav.segment = CONVERSATION;
    state.messages = [
      answer("Old answer"),
      answer("Latest answer"),
      answer("Saved as a page: X.", {
        metadata: {
          kind: "action",
          action: { type: "capture", page_id: CONVERSATION, title: "X" },
        },
      }),
    ];
    renderChat();
    await userEvent.type(screen.getByTestId("composer-input"), "Save this as a page.{Enter}");
    expect(actions.saveText).toHaveBeenCalledWith("Latest answer", "Save this as a page.");
  });

  it("sends questions in the open conversation", async () => {
    nav.segment = CONVERSATION;
    renderChat();
    await userEvent.type(screen.getByTestId("composer-input"), "And then?{Enter}");
    expect(send).toHaveBeenCalledWith("And then?", CONVERSATION);
  });
});

describe("AskWorkspace deep link and availability", () => {
  it("asks the ?q= question once in a new conversation and strips the parameter", () => {
    nav.params = new URLSearchParams("q=When does Atlas launch?");
    const { rerender } = renderChat();
    rerender(
      <TooltipProvider>
        <AskWorkspace>{null}</AskWorkspace>
      </TooltipProvider>,
    );
    expect(send).toHaveBeenCalledTimes(1);
    expect(send).toHaveBeenCalledWith("When does Atlas launch?", null);
    expect(replace).toHaveBeenCalledWith("/ask", { scroll: false });
  });

  it("does not auto-ask when answering is unavailable and explains why, keeping the composer", async () => {
    nav.params = new URLSearchParams("q=hello");
    state.capabilities = {
      data: caps({ available: false, reason: "No language model is configured.", code: "x" }),
      isFetched: true,
      isError: false,
    };
    renderChat();
    expect(send).not.toHaveBeenCalled();
    expect(screen.getByTestId("ask-unavailable")).toHaveTextContent(
      "No language model is configured.",
    );
    await userEvent.type(screen.getByTestId("composer-input"), "hello{Enter}");
    expect(send).not.toHaveBeenCalled();
    expect(actions.setError).toHaveBeenCalledWith("No language model is configured.");
  });

  it("waits for capabilities before auto-asking", () => {
    nav.params = new URLSearchParams("q=hello");
    state.capabilities = { data: undefined, isFetched: false, isError: false };
    renderChat();
    expect(send).not.toHaveBeenCalled();
  });
});

describe("helpers", () => {
  it("greets by time of day and falls back to Hello", () => {
    expect(greeting(8, "Asha")).toBe("Good morning, Asha");
    expect(greeting(14, "Asha")).toBe("Good afternoon, Asha");
    expect(greeting(21, "Asha")).toBe("Good evening, Asha");
    expect(greeting(2, "Asha")).toBe("Good evening, Asha");
    expect(greeting(8, null)).toBe("Hello");
    expect(greeting(null, null)).toBe("Hello");
  });

  it("finds the last real answer, skipping actions and failures", () => {
    const messages = [
      answer("First"),
      answer("Broken", { status: "failed" }),
      answer("Saved", { metadata: { kind: "action" } }),
    ];
    expect(lastAnswerOf(messages, IDLE, null)).toBe("First");
    expect(lastAnswerOf([], IDLE, null)).toBeNull();
    expect(
      lastAnswerOf(
        messages,
        { ...IDLE, phase: "done", final: answer("Streamed"), conversationId: null },
        null,
      ),
    ).toBe("Streamed");
  });
});

describe("AskWorkspace answer options", () => {
  function withWebSearch(available: boolean, reason: string | null = null) {
    state.capabilities = {
      data: {
        ...caps({ available: true, reason: null, code: null }),
        web_search: { available, reason },
      },
      isFetched: true,
      isError: false,
    };
  }

  it("sends the defaults until something is chosen", () => {
    renderChat();
    expect(controllerArgs.getOptions!()).toEqual({
      mode: "auto",
      style: "default",
      webSearch: false,
    });
    expect(screen.getByTestId("mode-picker")).toHaveAccessibleName("Answer mode: Auto");
  });

  it("sends and remembers the chosen mode, writing style and web search", async () => {
    const user = userEvent.setup();
    withWebSearch(true);
    const { unmount } = renderChat();

    await user.click(screen.getByTestId("mode-picker"));
    const modes = screen.getByRole("menu", { name: "Answer mode" });
    expect(modes).toHaveTextContent("Thinks longer for harder problems");
    await user.click(screen.getByRole("menuitemradio", { name: /Deep reasoning/ }));
    expect(screen.getByTestId("mode-picker")).toHaveAccessibleName("Answer mode: Deep reasoning");

    await user.click(screen.getByTestId("composer-style"));
    await user.click(screen.getByRole("menuitemradio", { name: /Concise/ }));
    expect(screen.getByTestId("composer-style")).toHaveAccessibleName("Writing style: Concise");

    const web = screen.getByRole("button", { name: "Web search" });
    expect(web).toHaveAttribute("aria-pressed", "false");
    await user.click(web);
    expect(web).toHaveAttribute("aria-pressed", "true");

    expect(controllerArgs.getOptions!()).toEqual({
      mode: "deep",
      style: "concise",
      webSearch: true,
    });
    expect(JSON.parse(localStorage.getItem(PREFERENCES_STORAGE_KEY)!)).toEqual({
      mode: "deep",
      style: "concise",
      webSearch: true,
    });

    // Another visit in the same browser keeps the choices.
    unmount();
    renderChat();
    expect(screen.getByTestId("mode-picker")).toHaveAccessibleName("Answer mode: Deep reasoning");
    expect(screen.getByRole("button", { name: "Web search" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
  });

  it("disables web search with the reason when the server can't search the web", () => {
    localStorage.setItem(PREFERENCES_STORAGE_KEY, JSON.stringify({ webSearch: true }));
    withWebSearch(false, "No search provider is configured.");
    renderChat();
    const web = screen.getByTestId("composer-web-search");
    expect(web).toHaveAttribute("aria-disabled", "true");
    expect(web).toHaveAccessibleName("Web search: Web search isn't set up on this server");
    // A remembered "on" is not sent while the server can't search.
    expect(controllerArgs.getOptions!().webSearch).toBe(false);
  });

  it("disables web search when the server doesn't report it at all", () => {
    renderChat();
    expect(screen.getByTestId("composer-web-search")).toHaveAttribute("aria-disabled", "true");
  });
});
