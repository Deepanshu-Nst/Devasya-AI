import { describe, expect, it } from "vitest";

import type { Message } from "@/lib/api/ask-schemas";

import { IDLE, streamReducer, type StreamState } from "./stream-state";

const message: Message = {
  id: "m",
  role: "assistant",
  content: "Answer [S1]",
  status: "completed",
  error_code: null,
  created_at: "",
  completed_at: "",
  citations: [],
  metadata: {},
};

function run(actions: Parameters<typeof streamReducer>[1][]): StreamState {
  return actions.reduce(streamReducer, IDLE);
}

describe("streamReducer", () => {
  it("takes the stage only from status events and accumulates deltas", () => {
    const state = run([
      { type: "start", question: "q", conversationId: null },
      {
        type: "event",
        event: {
          type: "conversation",
          data: { conversation_id: "c", user_message_id: "u", assistant_message_id: "a" },
        },
      },
      { type: "event", event: { type: "status", data: { stage: "retrieving" } } },
      { type: "event", event: { type: "delta", data: { text: "Hel" } } },
      { type: "event", event: { type: "delta", data: { text: "lo" } } },
    ]);
    expect(state).toMatchObject({
      phase: "streaming",
      stage: "retrieving",
      text: "Hello",
      conversationId: "c",
    });
  });

  it("done keeps the validated message and ends the stream", () => {
    const state = run([
      { type: "start", question: "q", conversationId: "c" },
      { type: "event", event: { type: "delta", data: { text: "raw [S99]" } } },
      { type: "event", event: { type: "done", data: { message } } },
      { type: "event", event: { type: "delta", data: { text: "late" } } },
    ]);
    expect(state.phase).toBe("done");
    expect(state.final).toBe(message);
    expect(state.text).toBe("raw [S99]");
  });

  it("records terminal errors and stops", () => {
    const failed = run([
      { type: "start", question: "q", conversationId: null },
      { type: "event", event: { type: "error", data: { code: "llm_error", message: "x" } } },
    ]);
    expect(failed).toMatchObject({ phase: "failed", error: { code: "llm_error" } });
    const stopped = run([
      { type: "start", question: "q", conversationId: null },
      { type: "stopped" },
    ]);
    expect(stopped).toMatchObject({ phase: "failed", stopped: true });
  });
});
