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
  },
}));
vi.mock("../talk/use-talk-session", () => ({
  useTalkSession: () => ({ controller: talk.controller, state: talk.state }),
}));
vi.mock("../workspace/use-workspace", () => ({
  useWorkspaceScope: () => ({ userId: "u", workspaceId: "w", role: "editor" }),
}));

import { MIC_BLOCKED, useChatVoice, voiceProblemText } from "./use-chat-voice";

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

function setup(conversationId: string | null) {
  const client = new QueryClient();
  const invalidate = vi.spyOn(client, "invalidateQueries");
  const onConversation = vi.fn();
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  const hook = renderHook(
    ({ id }: { id: string | null }) =>
      useChatVoice({ workspaceId: "w", conversationId: id, onConversation }),
    { wrapper, initialProps: { id: conversationId } },
  );
  return { hook, invalidate, onConversation };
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
    });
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
