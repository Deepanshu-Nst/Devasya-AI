import type { AskEvent, AskStage, Message } from "@/lib/api/ask-schemas";
import type { AskGraph } from "@/lib/api/graph-schemas";

/**
 * Client state of one in-flight (or just finished) Ask request. The stage indicator is only
 * ever set from real `status` events; nothing is simulated.
 */
export interface StreamState {
  phase: "idle" | "streaming" | "done" | "failed";
  question: string | null;
  /** Known after the `conversation` event (or from the start for an existing conversation). */
  conversationId: string | null;
  /** Stored messages of this request; history hides them while the stream shows them. */
  messageIds: string[];
  stage: AskStage | null;
  /** Knowledge graph context (M7 `graph` event, sent before the tokens). */
  graph: AskGraph | null;
  /** Raw streamed text. Displayed while streaming; replaced by `final.content` on done. */
  text: string;
  final: Message | null;
  error: { code: string; message: string } | null;
  stopped: boolean;
  /** True once the stored conversation was refetched after the stream ended. */
  settled: boolean;
}

export const IDLE: StreamState = {
  phase: "idle",
  question: null,
  conversationId: null,
  messageIds: [],
  stage: null,
  graph: null,
  text: "",
  final: null,
  error: null,
  stopped: false,
  settled: false,
};

/** The final message, with web sources sent beside it moved into its metadata. */
function withWebSources(data: Extract<AskEvent, { type: "done" }>["data"]): Message {
  const { message, web_sources: sources } = data;
  if (!sources?.length || message.metadata.web_sources?.length) return message;
  return { ...message, metadata: { ...message.metadata, web_sources: sources } };
}

export type StreamAction =
  | { type: "start"; question: string; conversationId: string | null }
  | { type: "event"; event: AskEvent }
  | { type: "failed"; code: string; message: string }
  | { type: "stopped" }
  | { type: "settled" }
  | { type: "reset" };

export function streamReducer(state: StreamState, action: StreamAction): StreamState {
  switch (action.type) {
    case "start":
      return {
        ...IDLE,
        phase: "streaming",
        question: action.question,
        conversationId: action.conversationId,
      };
    case "reset":
      return IDLE;
    case "settled":
      // Done and stopped answers now live in the stored history. Errors stay for retry.
      return state.phase === "failed" && !state.stopped ? { ...state, settled: true } : IDLE;
    case "stopped":
      return state.phase === "streaming" ? { ...state, phase: "failed", stopped: true } : state;
    case "failed":
      return state.phase === "done"
        ? state
        : { ...state, phase: "failed", error: { code: action.code, message: action.message } };
    case "event": {
      if (state.phase !== "streaming") return state;
      const { event } = action;
      switch (event.type) {
        case "conversation":
          return {
            ...state,
            conversationId: event.data.conversation_id,
            messageIds: [event.data.user_message_id, event.data.assistant_message_id],
          };
        case "status":
          return { ...state, stage: event.data.stage };
        case "delta":
          return { ...state, text: state.text + event.data.text };
        case "retrieval":
          return state;
        case "graph":
          return { ...state, graph: event.data };
        case "done":
          return { ...state, phase: "done", stage: null, final: withWebSources(event.data) };
        case "error":
          return {
            ...state,
            phase: "failed",
            stage: null,
            error: { code: event.data.code, message: event.data.message ?? "" },
          };
      }
    }
  }
}
