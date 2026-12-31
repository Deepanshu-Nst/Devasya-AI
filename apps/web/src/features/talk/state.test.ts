import { describe, expect, it } from "vitest";

import type { ServerMessage } from "./protocol";
import { INITIAL_TALK_STATE, talkReducer, type TalkAction, type TalkState } from "./state";

function run(actions: TalkAction[], from: TalkState = INITIAL_TALK_STATE): TalkState {
  return actions.reduce(talkReducer, from);
}
const server = (message: ServerMessage): TalkAction => ({ type: "server", message });
const started = (id: number, utterance = "u1"): ServerMessage => ({
  type: "turn.started",
  turn_id: id,
  mode: "ask",
  utterance_id: utterance,
});

describe("talkReducer: transcripts", () => {
  it("partials are display-only and cleared by the final", () => {
    const s = run([server({ type: "transcript.partial", utterance_id: "u1", text: "how many" })]);
    expect(s.partial).toBe("how many");
    expect(s.draft).toBeNull();
    const done = run(
      [server({ type: "transcript.final", utterance_id: "u1", text: "How many days?" })],
      s,
    );
    expect(done.partial).toBe("");
  });

  it("push-to-talk keeps the final as an editable draft (edit-before-send)", () => {
    const s = run([
      { type: "input-mode", inputMode: "push-to-talk" },
      server({ type: "transcript.final", utterance_id: "u1", text: "add a note" }),
      { type: "draft-edit", text: "add a note to Home" },
    ]);
    expect(s.draft).toEqual({ utteranceId: "u1", text: "add a note to Home" });
    const sent = run([{ type: "draft-sent", utteranceId: "u1", text: "add a note to Home" }], s);
    expect(sent.draft).toBeNull();
    expect(run([server(started(1))], sent).turns[0]?.userText).toBe("add a note to Home");
  });

  it("hands-free creates no draft; the turn shows the final text", () => {
    const s = run([
      server({ type: "transcript.final", utterance_id: "u1", text: "What is the policy?" }),
      server(started(1)),
    ]);
    expect(s.draft).toBeNull();
    expect(s.turns[0]?.userText).toBe("What is the policy?");
  });

  it("an empty final creates nothing", () => {
    const s = run([
      { type: "input-mode", inputMode: "push-to-talk" },
      server({ type: "transcript.final", utterance_id: "u1", text: "" }),
    ]);
    expect(s.draft).toBeNull();
    expect(s.utterances).toEqual({});
  });
});

describe("talkReducer: turns", () => {
  it("thinking -> speaking -> listening with streamed answer and citations", () => {
    let s = run([server(started(1))]);
    expect(s.phase).toBe("thinking");
    s = run(
      [
        server({ type: "answer.delta", turn_id: 1, text: "Twenty-five " }),
        server({ type: "answer.delta", turn_id: 1, text: "days." }),
        server({ type: "tts.start", turn_id: 1 }),
      ],
      s,
    );
    expect(s.phase).toBe("speaking");
    expect(s.turns[0]).toMatchObject({ answer: "Twenty-five days.", status: "answering" });
    s = run(
      [
        server({
          type: "answer.done",
          turn_id: 1,
          conversation_id: "c1",
          text: "Twenty-five days. [S1]",
          citations: [{ not: "a citation" }],
        }),
        server({ type: "turn.done", turn_id: 1 }),
      ],
      s,
    );
    expect(s.phase).toBe("listening");
    expect(s.currentTurnId).toBeNull();
    expect(s.conversationId).toBe("c1");
    expect(s.turns[0]).toMatchObject({
      status: "done",
      answer: "Twenty-five days. [S1]",
      citations: [],
    });
  });

  it("ignores deltas for a turn that is not current", () => {
    const s = run([
      server(started(1)),
      server(started(2)),
      server({ type: "answer.delta", turn_id: 1, text: "late" }),
    ]);
    expect(s.turns.find((t) => t.turnId === 1)?.answer).toBe("");
  });

  it("interrupted marks the turn and returns to listening; later events for it do not revive it", () => {
    const s = run([
      server(started(1)),
      server({ type: "tts.start", turn_id: 1 }),
      server({ type: "turn.interrupted", turn_id: 1, reason: "barge_in" }),
      server({ type: "turn.done", turn_id: 1 }),
      server({ type: "tts.start", turn_id: 1 }),
    ]);
    expect(s.turns[0]?.status).toBe("interrupted");
    expect(s.phase).toBe("listening");
  });

  it("an error while thinking frees the session and shows the message once", () => {
    const err: ServerMessage = {
      type: "error",
      code: "x",
      message: "Could not answer",
      retryable: true,
    };
    const s = run([server(started(1)), server(err), server(err)]);
    expect(s.phase).toBe("listening");
    expect(s.notices).toHaveLength(1);
  });
});

describe("talkReducer: session and delegate", () => {
  it("returning to idle drops live state but keeps the transcript", () => {
    const s = run([
      server(started(1)),
      { type: "ptt", held: true },
      { type: "status", status: "live" },
      { type: "status", status: "idle" },
    ]);
    expect(s.status).toBe("idle");
    expect(s.pttHeld).toBe(false);
    expect(s.currentTurnId).toBeNull();
    expect(s.turns).toHaveLength(1);
  });

  it("muting clears local speech and level", () => {
    const s = run([
      { type: "local-vad", speaking: true, level: 0.7 },
      { type: "muted", muted: true },
    ]);
    expect(s).toMatchObject({ muted: true, localSpeaking: false, level: 0 });
  });

  it("tracks a run, a pending changeset and the decision", () => {
    let s = run([
      server({ type: "agent.run", turn_id: 1, run_id: "r1", status: "queued" }),
      server({
        type: "agent.event",
        run_id: "r1",
        event_type: "plan",
        payload: { steps: [{}, {}] },
      }),
      server({
        type: "changeset.pending",
        changeset_id: "cs1",
        summary: "Append a note",
        spoken_summary: "I will append a note.",
        confirmation_id: "conf1",
      }),
    ]);
    expect(s.runs[0]?.events).toHaveLength(1);
    expect(s.pending).toMatchObject({ changesetId: "cs1", confirmationId: "conf1", busy: false });
    s = run([{ type: "changeset-busy" }], s);
    expect(s.pending?.busy).toBe(true);
    s = run([server({ type: "changeset.decided", changeset_id: "cs1", status: "applied" })], s);
    expect(s.pending).toBeNull();
    expect(s.decided).toEqual([{ changesetId: "cs1", status: "applied" }]);
  });

  it("a decision for another changeset keeps the pending card", () => {
    const s = run([
      server({
        type: "changeset.pending",
        changeset_id: "cs2",
        summary: "s",
        spoken_summary: "s",
        confirmation_id: "c",
      }),
      server({ type: "changeset.decided", changeset_id: "cs1", status: "rejected" }),
    ]);
    expect(s.pending?.changesetId).toBe("cs2");
  });
});

describe("talkReducer: chat conversation", () => {
  it("sets the conversation of a new chat-voice session and drops earlier turns", () => {
    const before = run([server(started(1))]);
    expect(before.turns).toHaveLength(1);
    const s = run([{ type: "conversation", conversationId: "c1" }], before);
    expect(s.conversationId).toBe("c1");
    expect(s.turns).toEqual([]);
    expect(run([{ type: "conversation", conversationId: null }], s).conversationId).toBeNull();
  });
});
