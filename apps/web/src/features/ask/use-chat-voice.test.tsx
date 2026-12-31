import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { INITIAL_TALK_STATE, type TalkState, type TurnView } from "../talk/state";

const talk = vi.hoisted(() => ({
  state: null as unknown as TalkState,
  controller: {
    start: vi.fn(),
    stop: vi.fn(),
    interrupt: vi.fn(),
    getSnapshot: vi.fn(),
    answerUtterance: vi.fn(),
    acknowledge: vi.fn(),
  },
}));
vi.mock("../talk/use-talk-session", () => ({
  useTalkSession: () => ({ controller: talk.controller, state: talk.state }),
}));
vi.mock("../workspace/use-workspace", () => ({
  useWorkspaceScope: () => ({ userId: "u", workspaceId: "w", role: "editor" }),
}));

import {
  MIC_BLOCKED,
  useChatVoice,
  voiceProblemText,
  type VoiceActionHandler,
} from "./use-chat-voice";
import { TITLE_REFRESH_DELAYS_MS } from "./use-title-refresh";

const C1 = "11111111-1111-4111-8111-111111111111";
const C2 = "22222222-2222-4222-8222-222222222222";

function turn(id: number, status: TurnView["status"], conversationId: string | null): TurnView {
  return {
    turnId: id,
    mode: "ask",
    utteranceId: `u${id}`,
    userText: "hi",
    answer: "hello",
    citations: [],
    conversationId,
    status,
  };
}

const LAST_ANSWER = "RL trains agents with rewards.";

function setup(
  conversationId: string | null,
  onAction: VoiceActionHandler = () => Promise.resolve("saved"),
) {
  const client = new QueryClient();
  const invalidate = vi.spyOn(client, "invalidateQueries");
  const onConversation = vi.fn();
  const onUnconfirmed = vi.fn();
  const action = vi.fn(onAction);
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  const hook = renderHook(
    ({ id }: { id: string | null }) =>
      useChatVoice({
        workspaceId: "w",
        conversationId: id,
        onConversation,
        lastAnswer: LAST_ANSWER,
        onAction: action,
        onUnconfirmed,
      }),
    { wrapper, initialProps: { id: conversationId } },
  );
  return { hook, invalidate, onConversation, onAction: action, onUnconfirmed };
}

/** Adds final transcripts to the live session state and re-renders. */
async function hear(
  hook: { rerender: (props: { id: string | null }) => void },
  utterances: Record<string, string>,
) {
  talk.state = {
    ...talk.state,
    status: "live",
    utterances: { ...talk.state.utterances, ...utterances },
  };
  await act(async () => hook.rerender({ id: C1 }));
}

beforeEach(() => {
  vi.clearAllMocks();
  talk.state = INITIAL_TALK_STATE;
  talk.controller.getSnapshot.mockImplementation(() => talk.state);
});

describe("useChatVoice", () => {
  it("starts an ask-mode session in the conversation on screen", () => {
    const { hook } = setup(C1);
    act(() => hook.result.current.start());
    expect(talk.controller.start).toHaveBeenCalledWith({
      mode: "ask",
      voice: null,
      conversationId: C1,
      clientRouting: true,
    });
  });

  it("answers spoken questions right away, once each", async () => {
    const { hook, onAction } = setup(C1);
    await hear(hook, { u1: "what is RL" });
    await hear(hook, { u2: "how does it work?" });
    expect(talk.controller.answerUtterance).toHaveBeenCalledTimes(2);
    expect(talk.controller.answerUtterance).toHaveBeenNthCalledWith(1, "u1", "what is RL");
    expect(onAction).not.toHaveBeenCalled();
    expect(hook.result.current.pending).toBeNull();
  });

  it("never saves or starts a task from speech alone: it waits for a confirm", async () => {
    const { hook, onAction } = setup(C1);
    await hear(hook, { u1: "save this as a page" });
    expect(onAction).not.toHaveBeenCalled();
    expect(talk.controller.answerUtterance).not.toHaveBeenCalled();
    expect(hook.result.current.pending).toEqual({
      utteranceId: "u1",
      transcript: "save this as a page",
    });
    expect(talk.controller.acknowledge).toHaveBeenCalledWith("u1", "confirm_on_screen");

    await act(async () => hook.result.current.confirm("save this as a page"));
    expect(onAction).toHaveBeenCalledWith(
      { kind: "capture", content: LAST_ANSWER, useLastAnswer: true },
      "save this as a page",
      "save this as a page",
    );
    expect(talk.controller.acknowledge).toHaveBeenLastCalledWith("u1", "saved");
    expect(hook.result.current.pending).toBeNull();
  });

  it("routes the corrected text again and keeps what was heard", async () => {
    const { hook, onAction } = setup(C1, () => Promise.resolve("task_started"));
    await hear(hook, { u1: "save: call Ana on fried egg" });
    await act(async () => hook.result.current.confirm("Create a page for Ana's Friday call"));
    expect(onAction).toHaveBeenCalledWith(
      { kind: "task", request: "Create a page for Ana's Friday call" },
      "Create a page for Ana's Friday call",
      "save: call Ana on fried egg",
    );
    expect(talk.controller.acknowledge).toHaveBeenLastCalledWith("u1", "task_started");
  });

  it("answers a correction that now reads like a question", async () => {
    const { hook, onAction } = setup(C1);
    await hear(hook, { u1: "delete my notes about pricing" });
    await act(async () => hook.result.current.confirm("what are my notes about pricing?"));
    expect(onAction).not.toHaveBeenCalled();
    expect(talk.controller.answerUtterance).toHaveBeenCalledWith(
      "u1",
      "what are my notes about pricing?",
    );
  });

  it("'Just answer it' sends the corrected text to the answer pipeline", async () => {
    talk.controller.getSnapshot.mockImplementation(() => ({ ...talk.state, currentTurnId: 3 }));
    const { hook, onAction } = setup(C1);
    await hear(hook, { u1: "remember that time we went to Goa" });
    expect(hook.result.current.pending).toBeNull(); // a question, answered directly
    await hear(hook, { u2: "save this as a page" });
    act(() => hook.result.current.answerInstead("  explain this answer  "));
    // The spoken prompt is still playing: it is stopped before the answer starts.
    expect(talk.controller.interrupt).toHaveBeenCalled();
    expect(talk.controller.answerUtterance).toHaveBeenLastCalledWith("u2", "explain this answer");
    expect(onAction).not.toHaveBeenCalled();
    expect(hook.result.current.pending).toBeNull();
  });

  it("cancel does nothing and says so", async () => {
    const { hook, onAction } = setup(C1);
    await hear(hook, { u1: "delete my notes about pricing" });
    act(() => hook.result.current.cancel());
    expect(talk.controller.acknowledge).toHaveBeenLastCalledWith("u1", "cancelled");
    expect(onAction).not.toHaveBeenCalled();
    expect(hook.result.current.pending).toBeNull();
  });

  it("acknowledges a failure when the action throws", async () => {
    const { hook } = setup(C1, () => Promise.reject(new Error("boom")));
    await hear(hook, { u1: "save: x" });
    await act(async () => hook.result.current.confirm("save: x"));
    expect(talk.controller.acknowledge).toHaveBeenLastCalledWith("u1", "failed");
    expect(talk.controller.answerUtterance).not.toHaveBeenCalled();
  });

  describe("speaking again while a confirmation is pending (the session never waits)", () => {
    it("a spoken 'cancel' cancels it", async () => {
      const { hook, onAction } = setup(C1);
      await hear(hook, { u1: "save this as a page" });
      await hear(hook, { u2: "Never mind." });
      expect(hook.result.current.pending).toBeNull();
      expect(talk.controller.acknowledge).toHaveBeenLastCalledWith("u2", "cancelled");
      expect(talk.controller.answerUtterance).not.toHaveBeenCalled();
      expect(onAction).not.toHaveBeenCalled();
    });

    it("a spoken 'yes' is not a confirm: it is asked to confirm on screen", async () => {
      const { hook, onAction } = setup(C1);
      await hear(hook, { u1: "delete my notes about pricing" });
      await hear(hook, { u2: "Yes." });
      expect(hook.result.current.pending?.utteranceId).toBe("u1");
      expect(talk.controller.acknowledge).toHaveBeenLastCalledWith("u2", "confirm_on_screen");
      expect(onAction).not.toHaveBeenCalled();
    });

    it("a question is answered and the pending item stays", async () => {
      const { hook } = setup(C1);
      await hear(hook, { u1: "save this as a page" });
      await hear(hook, { u2: "what is RL" });
      expect(talk.controller.answerUtterance).toHaveBeenCalledWith("u2", "what is RL");
      expect(hook.result.current.pending?.utteranceId).toBe("u1");
    });

    it("another save or task replaces it", async () => {
      const { hook, onAction } = setup(C1);
      await hear(hook, { u1: "save this as a page" });
      await hear(hook, { u2: "Create a page for the Q3 offsite" });
      expect(hook.result.current.pending).toEqual({
        utteranceId: "u2",
        transcript: "Create a page for the Q3 offsite",
      });
      expect(onAction).not.toHaveBeenCalled();
    });

    it("'no' with no pending item is just a message", async () => {
      const { hook } = setup(C1);
      await hear(hook, { u1: "no" });
      expect(talk.controller.answerUtterance).toHaveBeenCalledWith("u1", "no");
    });
  });

  it("hands an unconfirmed item to the draft when the session ends", async () => {
    const { hook, onUnconfirmed, onAction } = setup(C1);
    await hear(hook, { u1: "save: call Ana" });
    talk.state = { ...talk.state, status: "idle" };
    await act(async () => hook.rerender({ id: C1 }));
    expect(hook.result.current.pending).toBeNull();
    expect(onUnconfirmed).toHaveBeenCalledWith("save: call Ana");
    expect(onAction).not.toHaveBeenCalled();
  });

  it("re-reads the thread after each finished turn and opens a new conversation once", () => {
    const { hook, invalidate, onConversation } = setup(null);
    talk.state = { ...INITIAL_TALK_STATE, status: "live", turns: [turn(1, "thinking", null)] };
    hook.rerender({ id: null });
    expect(invalidate).not.toHaveBeenCalled();

    talk.state = {
      ...talk.state,
      conversationId: C2,
      turns: [turn(1, "done", C2)],
    };
    hook.rerender({ id: null });
    const keys = invalidate.mock.calls.map((call) => JSON.stringify(call[0]?.queryKey));
    expect(keys).toContain(JSON.stringify(["user", "u", "workspace", "w", "conversations"]));
    expect(keys).toContain(
      JSON.stringify(["user", "u", "workspace", "w", "conversations", "detail", C2]),
    );
    expect(onConversation).toHaveBeenCalledWith(C2);

    invalidate.mockClear();
    hook.rerender({ id: C2 });
    expect(invalidate).not.toHaveBeenCalled();
    expect(onConversation).toHaveBeenCalledTimes(1);
  });

  it("re-reads the list again shortly after a voice turn started a conversation", () => {
    vi.useFakeTimers();
    try {
      const { hook, invalidate } = setup(null);
      talk.state = {
        ...INITIAL_TALK_STATE,
        status: "live",
        conversationId: C2,
        turns: [turn(1, "done", C2)],
      };
      hook.rerender({ id: null });
      invalidate.mockClear();
      act(() => vi.advanceTimersByTime(TITLE_REFRESH_DELAYS_MS[0]));
      const keys = invalidate.mock.calls.map((call) => JSON.stringify(call[0]?.queryKey));
      expect(keys).toContain(
        JSON.stringify(["user", "u", "workspace", "w", "conversations", "list"]),
      );
    } finally {
      vi.useRealTimers();
    }
  });

  it("ends the session when the user opens a different conversation", () => {
    talk.state = { ...INITIAL_TALK_STATE, status: "live", conversationId: C1 };
    const { hook } = setup(C1);
    expect(talk.controller.stop).not.toHaveBeenCalled();
    hook.rerender({ id: C2 });
    expect(talk.controller.stop).toHaveBeenCalled();
  });

  it("exposes interrupt and end", () => {
    const { hook } = setup(C1);
    hook.result.current.stopSpeaking();
    hook.result.current.end();
    expect(talk.controller.interrupt).toHaveBeenCalled();
    expect(talk.controller.stop).toHaveBeenCalled();
  });
});

describe("voiceProblemText", () => {
  it("explains a blocked microphone in plain words", () => {
    expect(voiceProblemText({ ...INITIAL_TALK_STATE, problem: "mic-denied" })).toBe(MIC_BLOCKED);
    expect(voiceProblemText({ ...INITIAL_TALK_STATE, problem: "no-device" })).toBe(
      "No microphone was found.",
    );
    expect(voiceProblemText(INITIAL_TALK_STATE)).toBeNull();
  });
});
