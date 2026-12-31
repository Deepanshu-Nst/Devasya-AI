import type { Citation } from "@/lib/api/ask-schemas";
import type { VoiceMode } from "@/lib/api/voice-schemas";
import type { LiveEvent } from "@/features/delegate/run-state";

import type { InputMode, TurnPhase } from "./gate";
import { validCitations, type ServerMessage } from "./protocol";

export type SessionStatus =
  "idle" | "requesting-mic" | "connecting" | "live" | "reconnecting" | "stopping";

export type SessionProblem =
  | "mic-denied"
  | "no-device"
  | "unsupported"
  | "not-configured"
  | "connection-failed"
  | "session-ended"
  | "mic-failed"
  | "busy";

export interface TurnView {
  turnId: number;
  mode: VoiceMode;
  utteranceId: string;
  userText: string;
  answer: string;
  citations: Citation[];
  conversationId: string | null;
  status: "thinking" | "answering" | "done" | "interrupted";
}

export interface RunView {
  runId: string;
  status: string;
  events: LiveEvent[];
}

export interface PendingChangeset {
  changesetId: string;
  summary: string;
  spokenSummary: string;
  confirmationId: string;
  busy: boolean;
}

export interface DecidedChangeset {
  changesetId: string;
  status: string;
}

export interface Notice {
  id: number;
  tone: "warning" | "error" | "info";
  text: string;
}

export interface Draft {
  utteranceId: string;
  text: string;
}

export interface TalkState {
  status: SessionStatus;
  problem: SessionProblem | null;
  mode: VoiceMode;
  inputMode: InputMode;
  muted: boolean;
  pttHeld: boolean;
  /** Local VAD says the user is speaking. */
  localSpeaking: boolean;
  level: number;
  phase: TurnPhase;
  currentTurnId: number | null;
  partial: string;
  draft: Draft | null;
  /** Final transcripts by utterance id (bounded). */
  utterances: Record<string, string>;
  turns: TurnView[];
  conversationId: string | null;
  runs: RunView[];
  pending: PendingChangeset | null;
  decided: DecidedChangeset[];
  notices: Notice[];
  endedReason: string | null;
  replayAvailable: boolean;
}

export const INITIAL_TALK_STATE: TalkState = {
  status: "idle",
  problem: null,
  mode: "ask",
  inputMode: "hands-free",
  muted: false,
  pttHeld: false,
  localSpeaking: false,
  level: 0,
  phase: "listening",
  currentTurnId: null,
  partial: "",
  draft: null,
  utterances: {},
  turns: [],
  conversationId: null,
  runs: [],
  pending: null,
  decided: [],
  notices: [],
  endedReason: null,
  replayAvailable: false,
};

export type TalkAction =
  | { type: "server"; message: ServerMessage }
  | { type: "status"; status: SessionStatus }
  | { type: "problem"; problem: SessionProblem }
  | { type: "mode"; mode: VoiceMode }
  | { type: "conversation"; conversationId: string | null }
  | { type: "input-mode"; inputMode: InputMode }
  | { type: "muted"; muted: boolean }
  | { type: "ptt"; held: boolean }
  | { type: "local-vad"; speaking: boolean; level: number }
  | { type: "draft-edit"; text: string }
  | { type: "draft-sent"; utteranceId: string; text: string }
  | { type: "draft-discard" }
  | { type: "changeset-busy" }
  | { type: "notice"; tone: Notice["tone"]; text: string }
  | { type: "dismiss-notice"; id: number }
  | { type: "replay-available"; available: boolean }
  | { type: "turn-reset" }
  | { type: "reset-session" };

const MAX_TURNS = 50;
const MAX_NOTICES = 4;
const MAX_UTTERANCES = 16;
const MAX_EVENTS = 60;

function patchTurn(state: TalkState, turnId: number, patch: Partial<TurnView>): TalkState {
  return {
    ...state,
    turns: state.turns.map((t) => (t.turnId === turnId ? { ...t, ...patch } : t)),
  };
}

function addNotice(state: TalkState, tone: Notice["tone"], text: string): TalkState {
  if (state.notices.some((n) => n.text === text)) return state;
  const id = (state.notices.at(-1)?.id ?? 0) + 1;
  return { ...state, notices: [...state.notices, { id, tone, text }].slice(-MAX_NOTICES) };
}

function endTurn(state: TalkState, turnId: number): TalkState {
  if (state.currentTurnId !== turnId) return state;
  return { ...state, currentTurnId: null, phase: "listening" };
}

function applyServer(state: TalkState, m: ServerMessage): TalkState {
  switch (m.type) {
    case "vad":
      return state;
    case "transcript.partial":
      return { ...state, partial: m.text };
    case "transcript.final": {
      const utterances = { ...state.utterances };
      if (m.text) utterances[m.utterance_id] = m.text;
      for (const key of Object.keys(utterances).slice(0, -MAX_UTTERANCES)) delete utterances[key];
      const base = { ...state, partial: "", utterances };
      // Push-to-talk: the user reviews and may edit before sending. Hands-free auto-sends
      // on the server, so the final text is only shown (as the turn's user message).
      return state.inputMode === "push-to-talk" && m.text
        ? { ...base, draft: { utteranceId: m.utterance_id, text: m.text } }
        : base;
    }
    case "turn.started": {
      const turn: TurnView = {
        turnId: m.turn_id,
        mode: m.mode,
        utteranceId: m.utterance_id,
        userText: state.utterances[m.utterance_id] ?? "",
        answer: "",
        citations: [],
        conversationId: state.conversationId,
        status: "thinking",
      };
      return {
        ...state,
        currentTurnId: m.turn_id,
        phase: "thinking",
        partial: "",
        turns: [...state.turns, turn].slice(-MAX_TURNS),
      };
    }
    case "answer.delta": {
      const turn = state.turns.find((t) => t.turnId === m.turn_id);
      if (!turn || state.currentTurnId !== m.turn_id) return state;
      return patchTurn(state, m.turn_id, { answer: turn.answer + m.text, status: "answering" });
    }
    case "answer.done": {
      if (!state.turns.some((t) => t.turnId === m.turn_id)) return state;
      const conversationId = m.conversation_id ?? state.conversationId;
      const next = patchTurn(state, m.turn_id, {
        answer: m.text,
        citations: validCitations(m.citations),
        conversationId,
        status: "done",
      });
      return { ...next, conversationId };
    }
    case "tts.start":
      return state.currentTurnId === m.turn_id ? { ...state, phase: "speaking" } : state;
    case "tts.end":
      return state;
    case "turn.interrupted": {
      const next = state.turns.some((t) => t.turnId === m.turn_id)
        ? patchTurn(state, m.turn_id, { status: "interrupted" })
        : state;
      return endTurn(next, m.turn_id);
    }
    case "turn.done": {
      const turn = state.turns.find((t) => t.turnId === m.turn_id);
      const next =
        turn && turn.status !== "interrupted"
          ? patchTurn(state, m.turn_id, { status: "done" })
          : state;
      return endTurn(next, m.turn_id);
    }
    case "agent.run": {
      if (state.runs.some((r) => r.runId === m.run_id)) {
        return {
          ...state,
          runs: state.runs.map((r) => (r.runId === m.run_id ? { ...r, status: m.status } : r)),
        };
      }
      return { ...state, runs: [...state.runs, { runId: m.run_id, status: m.status, events: [] }] };
    }
    case "agent.event": {
      const runs = state.runs.some((r) => r.runId === m.run_id)
        ? state.runs
        : [...state.runs, { runId: m.run_id, status: "running", events: [] }];
      return {
        ...state,
        runs: runs.map((r) => {
          if (r.runId !== m.run_id) return r;
          const seq = (r.events.at(-1)?.seq ?? 0) + 1;
          const status =
            m.event_type === "status" && typeof m.payload.status === "string"
              ? m.payload.status
              : r.status;
          return {
            ...r,
            status,
            events: [...r.events, { seq, type: m.event_type, payload: m.payload }].slice(
              -MAX_EVENTS,
            ),
          };
        }),
      };
    }
    case "changeset.pending":
      return {
        ...state,
        pending: {
          changesetId: m.changeset_id,
          summary: m.summary,
          spokenSummary: m.spoken_summary,
          confirmationId: m.confirmation_id,
          busy: false,
        },
      };
    case "changeset.decided": {
      const pending = state.pending?.changesetId === m.changeset_id ? null : state.pending;
      return {
        ...state,
        pending,
        decided: [
          ...state.decided.filter((d) => d.changesetId !== m.changeset_id),
          { changesetId: m.changeset_id, status: m.status },
        ],
      };
    }
    case "error": {
      // A failed turn ends the turn; keep the session usable.
      const next = addNotice(state, m.retryable ? "warning" : "error", m.message);
      return state.currentTurnId !== null && state.phase === "thinking"
        ? { ...next, currentTurnId: null, phase: "listening" }
        : next;
    }
    case "session.ended":
      return { ...state, endedReason: m.reason };
    case "ready":
    case "pong":
      return state;
  }
}

export function talkReducer(state: TalkState, action: TalkAction): TalkState {
  switch (action.type) {
    case "server":
      return applyServer(state, action.message);
    case "status": {
      if (action.status === "idle") {
        // Everything tied to the live session is dropped; the transcript stays on screen.
        return {
          ...state,
          status: "idle",
          localSpeaking: false,
          level: 0,
          pttHeld: false,
          phase: "listening",
          currentTurnId: null,
          partial: "",
          draft: null,
          pending: null,
          replayAvailable: false,
        };
      }
      return {
        ...state,
        status: action.status,
        problem: action.status === "requesting-mic" ? null : state.problem,
      };
    }
    case "problem":
      return { ...state, problem: action.problem };
    case "mode":
      return { ...state, mode: action.mode };
    case "conversation":
      // A new chat-voice session: earlier turns already live in the stored thread.
      return { ...state, conversationId: action.conversationId, turns: [] };
    case "input-mode":
      return { ...state, inputMode: action.inputMode, pttHeld: false };
    case "muted":
      return {
        ...state,
        muted: action.muted,
        localSpeaking: action.muted ? false : state.localSpeaking,
        level: action.muted ? 0 : state.level,
      };
    case "ptt":
      return { ...state, pttHeld: action.held };
    case "local-vad":
      return state.localSpeaking === action.speaking && state.level === action.level
        ? state
        : { ...state, localSpeaking: action.speaking, level: action.level };
    case "draft-edit":
      return state.draft ? { ...state, draft: { ...state.draft, text: action.text } } : state;
    case "draft-sent":
      return {
        ...state,
        draft: null,
        utterances: { ...state.utterances, [action.utteranceId]: action.text },
      };
    case "draft-discard":
      return { ...state, draft: null };
    case "changeset-busy":
      return state.pending ? { ...state, pending: { ...state.pending, busy: true } } : state;
    case "notice":
      return addNotice(state, action.tone, action.text);
    case "dismiss-notice":
      return { ...state, notices: state.notices.filter((n) => n.id !== action.id) };
    case "replay-available":
      return state.replayAvailable === action.available
        ? state
        : { ...state, replayAvailable: action.available };
    case "turn-reset":
      return { ...state, currentTurnId: null, phase: "listening", partial: "" };
    case "reset-session":
      return { ...state, problem: null, endedReason: null, notices: [] };
  }
}

export function isSessionOpen(status: SessionStatus): boolean {
  return status === "live" || status === "reconnecting" || status === "connecting";
}
