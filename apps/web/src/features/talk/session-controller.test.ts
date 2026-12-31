import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { buildAudioFrame } from "./frames";
import { VoiceSessionController, type ControllerDeps } from "./session-controller";
import { endAllVoiceSessions } from "./session-registry";

// Browser APIs are replaced by in-memory FAKES. They stand in for the microphone, the audio
// graph and the voice server; nothing here proves browser or server behaviour (Playwright does).

class FakeTrack {
  enabled = true;
  stop = vi.fn();
  addEventListener = vi.fn();
}
class FakeStream {
  track = new FakeTrack();
  getTracks() {
    return [this.track];
  }
  getAudioTracks() {
    return [this.track];
  }
}
let contexts: FakeContext[] = [];
let nodes: FakeNode[] = [];
class FakeNode {
  port = {
    onmessage: null as ((event: { data: unknown }) => void) | null,
    postMessage: vi.fn(),
    close: vi.fn(),
  };
  connect = vi.fn();
  disconnect = vi.fn();
  constructor() {
    nodes.push(this);
  }
}
class FakeContext {
  state = "running";
  currentTime = 0;
  destination = {};
  audioWorklet = { addModule: vi.fn(async () => undefined) };
  close = vi.fn(async () => {
    this.state = "closed";
  });
  resume = vi.fn(async () => undefined);
  createMediaStreamSource = () => ({ connect: vi.fn() });
  createGain = () => ({ gain: { value: 1 }, connect: vi.fn() });
  createBuffer = (_c: number, length: number, rate: number) => ({
    duration: length / rate,
    copyToChannel: vi.fn(),
  });
  playing: { stop: ReturnType<typeof vi.fn>; onended: unknown }[] = [];
  createBufferSource = () => {
    const source = { buffer: null, onended: null, connect: vi.fn(), start: vi.fn(), stop: vi.fn() };
    this.playing.push(source);
    return source;
  };
  constructor() {
    contexts.push(this);
  }
}
let sockets: FakeSocket[] = [];
class FakeSocket {
  static OPEN = 1;
  readyState = 1;
  bufferedAmount = 0;
  binaryType = "";
  sent: (string | ArrayBufferLike)[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((event: { data: unknown }) => void) | null = null;
  onclose: ((event: { code: number }) => void) | null = null;
  onerror: (() => void) | null = null;
  close = vi.fn(() => {
    this.readyState = 3;
  });
  constructor(readonly url: string) {
    sockets.push(this);
  }
  send(data: string | ArrayBufferLike) {
    this.sent.push(data);
  }
  json() {
    return this.sent
      .filter((d): d is string => typeof d === "string")
      .map((d) => JSON.parse(d) as Record<string, unknown>);
  }
  binary() {
    return this.sent.filter((d) => typeof d !== "string");
  }
  serverSays(message: Record<string, unknown>) {
    this.onmessage?.({ data: JSON.stringify(message) });
  }
}

const ticket = {
  session_id: "11111111-1111-4111-8111-111111111111",
  ticket: "secret-ticket",
  ws_url: "ws://127.0.0.1:8000/api/v1/voice/ws",
  expires_at: "2030-01-01T00:00:00Z",
  audio_in: { encoding: "pcm_s16le", sample_rate: 16000, channels: 1, frame_ms: 20 },
  audio_out: { encoding: "pcm_s16le", sample_rate: 24000, channels: 1 },
};

let stream: FakeStream;
let getUserMedia: ReturnType<typeof vi.fn>;
let createSession: ReturnType<typeof vi.fn>;

function make(overrides: Partial<ControllerDeps> = {}) {
  return new VoiceSessionController({
    workspaceId: "w1",
    apiBase: "http://127.0.0.1:8000",
    workletUrl: "/worklets/capture-processor.js",
    createSession: createSession as never,
    getUserMedia: getUserMedia as never,
    WebSocketCtor: FakeSocket as never,
    ...overrides,
  });
}

/** Start and let the fake server accept the ticket. */
async function startLive(controller: VoiceSessionController, mode: "ask" | "delegate" = "ask") {
  const before = sockets.length;
  const started = controller.start({ mode, voice: null });
  await vi.waitFor(() => expect(sockets.length).toBeGreaterThan(before));
  const socket = sockets.at(-1)!;
  socket.onopen?.();
  socket.serverSays({ type: "ready", session_id: ticket.session_id });
  await started;
  return socket;
}

function frame(event: "start" | null = null, speaking = false) {
  return { data: { pcm: new ArrayBuffer(640), level: 0.5, speaking, event } };
}

beforeEach(() => {
  contexts = [];
  nodes = [];
  sockets = [];
  stream = new FakeStream();
  getUserMedia = vi.fn(async () => stream);
  createSession = vi.fn(async () => ticket);
  vi.stubGlobal("AudioContext", FakeContext);
  vi.stubGlobal("AudioWorkletNode", FakeNode);
  vi.stubGlobal("WebSocket", FakeSocket);
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("VoiceSessionController", () => {
  it("opens the mic with echo cancellation/noise suppression/AGC, authenticates in the first message and goes live", async () => {
    const controller = make();
    const socket = await startLive(controller);
    expect(getUserMedia).toHaveBeenCalledWith({
      audio: expect.objectContaining({
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
      }),
    });
    expect(socket.url).not.toContain("secret-ticket");
    expect(socket.json()[0]).toEqual({ type: "auth", ticket: "secret-ticket" });
    expect(socket.json()[1]).toMatchObject({ type: "config", hands_free: true, mode: "ask" });
    expect(controller.getSnapshot().status).toBe("live");
    controller.stop();
  });

  it("lets the chat route transcripts: client_routing config, ask submits and acks", async () => {
    const controller = make();
    const started = controller.start({ mode: "ask", voice: null, clientRouting: true });
    await vi.waitFor(() => expect(sockets.length).toBe(1));
    const socket = sockets[0]!;
    socket.onopen?.();
    socket.serverSays({ type: "ready", session_id: ticket.session_id });
    await started;
    expect(socket.json()[1]).toMatchObject({ type: "config", client_routing: true });
    controller.answerUtterance("u1", "  what is RL  ");
    controller.acknowledge("u2", "saved");
    expect(socket.json().slice(-2)).toEqual([
      { type: "turn.submit", utterance_id: "u1", text: "what is RL", mode: "ask" },
      { type: "turn.ack", utterance_id: "u2", outcome: "saved" },
    ]);
    controller.stop();
  });

  it("continues the chat conversation passed to start()", async () => {
    const controller = make();
    const conversation = "55555555-5555-4555-8555-555555555555";
    const started = controller.start({ mode: "ask", voice: null, conversationId: conversation });
    await vi.waitFor(() => expect(sockets.length).toBe(1));
    sockets[0]!.onopen?.();
    sockets[0]!.serverSays({ type: "ready", session_id: ticket.session_id });
    await started;
    expect(createSession).toHaveBeenCalledWith("ask", conversation);
    expect(controller.getSnapshot().conversationId).toBe(conversation);
    controller.stop();
  });

  it("does not touch the microphone before start()", () => {
    make();
    expect(getUserMedia).not.toHaveBeenCalled();
  });

  it("stop() releases everything: end message, socket, track, audio context, replay buffer", async () => {
    const controller = make();
    const socket = await startLive(controller);
    controller.stop();
    expect(socket.json().some((m) => m.type === "end")).toBe(true);
    expect(socket.close).toHaveBeenCalled();
    expect(stream.track.stop).toHaveBeenCalled();
    expect(contexts[0]!.close).toHaveBeenCalled();
    expect(nodes[0]!.disconnect).toHaveBeenCalled();
    expect(controller.getSnapshot().status).toBe("idle");
    // A stopped session never reopens the microphone by itself.
    await new Promise((r) => setTimeout(r, 20));
    expect(getUserMedia).toHaveBeenCalledTimes(1);
  });

  it.each([
    ["NotAllowedError", "mic-denied"],
    ["NotFoundError", "no-device"],
    ["NotReadableError", "mic-failed"],
  ])("maps a %s from getUserMedia to the %s state and opens no socket", async (name, problem) => {
    getUserMedia.mockRejectedValueOnce(new DOMException("nope", name));
    const controller = make();
    await controller.start({ mode: "ask", voice: null });
    expect(controller.getSnapshot()).toMatchObject({ status: "idle", problem });
    expect(sockets).toHaveLength(0);
    expect(createSession).not.toHaveBeenCalled();
  });

  it("reports a missing-provider response as not-configured and releases the microphone", async () => {
    const { ApiError } = await import("@/lib/api/errors");
    createSession.mockRejectedValueOnce(
      new ApiError("x", "http", { status: 503, code: "voice_not_configured" }),
    );
    const controller = make();
    await controller.start({ mode: "ask", voice: null });
    expect(controller.getSnapshot().problem).toBe("not-configured");
    expect(stream.track.stop).toHaveBeenCalled();
    expect(contexts[0]!.close).toHaveBeenCalled();
  });

  it("reports too many voice sessions as busy, not as a connection failure", async () => {
    const { ApiError } = await import("@/lib/api/errors");
    createSession.mockRejectedValueOnce(
      new ApiError("x", "http", { status: 429, code: "too_many_sessions" }),
    );
    const controller = make();
    await controller.start({ mode: "ask", voice: null });
    expect(controller.getSnapshot().problem).toBe("busy");
  });

  it("refuses a ws_url that is not the API origin", async () => {
    createSession.mockResolvedValueOnce({ ...ticket, ws_url: "ws://evil.test/ws" });
    const controller = make();
    await controller.start({ mode: "ask", voice: null });
    expect(sockets).toHaveLength(0);
    expect(controller.getSnapshot().problem).toBe("connection-failed");
    expect(stream.track.stop).toHaveBeenCalled();
  });

  it("sends microphone frames in hands-free mode, none while muted, and mute/unmute messages", async () => {
    const controller = make();
    const socket = await startLive(controller);
    nodes[0]!.port.onmessage!(frame());
    expect(socket.binary()).toHaveLength(1);
    controller.setMuted(true);
    nodes[0]!.port.onmessage!(frame());
    expect(socket.binary()).toHaveLength(1);
    expect(stream.track.enabled).toBe(false);
    controller.setMuted(false);
    expect(socket.json().map((m) => m.type)).toEqual(expect.arrayContaining(["mute", "unmute"]));
    controller.stop();
  });

  it("push-to-talk sends only while held, then flushes silence so the server can endpoint", async () => {
    const controller = make();
    const socket = await startLive(controller);
    controller.setInputMode("push-to-talk");
    nodes[0]!.port.onmessage!(frame());
    expect(socket.binary()).toHaveLength(0);
    controller.setPushToTalk(true);
    nodes[0]!.port.onmessage!(frame());
    expect(socket.binary()).toHaveLength(1);
    controller.setPushToTalk(false);
    expect(socket.binary().length).toBeGreaterThan(40);
    nodes[0]!.port.onmessage!(frame());
    expect(socket.binary().length).toBeGreaterThan(40);
    expect(socket.json().some((m) => m.type === "config" && m.hands_free === false)).toBe(true);
    controller.stop();
  });

  it("local barge-in: speech start while speaking stops playback at once and sends interrupt", async () => {
    const controller = make();
    const socket = await startLive(controller);
    socket.serverSays({ type: "turn.started", turn_id: 1, mode: "ask", utterance_id: "u1" });
    socket.serverSays({ type: "tts.start", turn_id: 1 });
    socket.onmessage!({ data: buildAudioFrame(1, 0, new Int16Array(2400).fill(1000)) });
    const playing = contexts[0]!.playing;
    expect(playing).toHaveLength(1);
    nodes[0]!.port.onmessage!(frame("start", true));
    expect(playing[0]!.stop).toHaveBeenCalled();
    expect(socket.json().some((m) => m.type === "interrupt")).toBe(true);
    expect(controller.getSnapshot()).toMatchObject({ phase: "listening", currentTurnId: null });
    expect(controller.getSnapshot().turns[0]?.status).toBe("interrupted");
    // Late audio of the interrupted turn is dropped.
    socket.onmessage!({ data: buildAudioFrame(1, 1, new Int16Array(2400).fill(1000)) });
    expect(contexts[0]!.playing).toHaveLength(1);
    controller.stop();
  });

  it("does not barge in when nothing is being said by Devasya", async () => {
    const controller = make();
    const socket = await startLive(controller);
    nodes[0]!.port.onmessage!(frame("start", true));
    expect(socket.json().some((m) => m.type === "interrupt")).toBe(false);
    controller.stop();
  });

  it("drops audio from a turn that is not current", async () => {
    const controller = make();
    const socket = await startLive(controller);
    socket.serverSays({ type: "turn.started", turn_id: 2, mode: "ask", utterance_id: "u" });
    socket.onmessage!({ data: buildAudioFrame(1, 0, new Int16Array(240).fill(5)) });
    expect(contexts[0]!.playing).toHaveLength(0);
    socket.onmessage!({ data: buildAudioFrame(2, 0, new Int16Array(240).fill(5)) });
    expect(contexts[0]!.playing).toHaveLength(1);
    controller.stop();
  });

  it("a new turn stops the previous turn's audio", async () => {
    const controller = make();
    const socket = await startLive(controller);
    socket.serverSays({ type: "turn.started", turn_id: 1, mode: "ask", utterance_id: "u1" });
    socket.onmessage!({ data: buildAudioFrame(1, 0, new Int16Array(2400).fill(5)) });
    socket.serverSays({ type: "turn.started", turn_id: 2, mode: "ask", utterance_id: "u2" });
    expect(contexts[0]!.playing[0]!.stop).toHaveBeenCalled();
    controller.stop();
  });

  it("approve sends the changeset and confirmation ids exactly once", async () => {
    const controller = make();
    const socket = await startLive(controller, "delegate");
    socket.serverSays({
      type: "changeset.pending",
      changeset_id: "cs1",
      summary: "s",
      spoken_summary: "s",
      confirmation_id: "conf1",
    });
    controller.decide("approve");
    controller.decide("approve");
    const approvals = socket.json().filter((m) => m.type === "approve");
    expect(approvals).toEqual([{ type: "approve", changeset_id: "cs1", confirmation_id: "conf1" }]);
    controller.stop();
  });

  it("ends on the server's idle timeout without reconnecting", async () => {
    vi.useFakeTimers();
    const controller = make();
    const socket = await startLive(controller);
    socket.serverSays({ type: "session.ended", reason: "idle_timeout" });
    expect(controller.getSnapshot()).toMatchObject({ status: "idle", problem: "session-ended" });
    expect(stream.track.stop).toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(20_000);
    expect(createSession).toHaveBeenCalledTimes(1);
  });

  it("reconnects with a new ticket after network loss, keeping the microphone", async () => {
    vi.useFakeTimers();
    const controller = make();
    const first = await startLive(controller);
    first.onclose!({ code: 1006 });
    expect(controller.getSnapshot().status).toBe("reconnecting");
    expect(stream.track.stop).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(600);
    expect(createSession).toHaveBeenCalledTimes(2);
    const second = sockets.at(-1)!;
    expect(second).not.toBe(first);
    second.onopen?.();
    second.serverSays({ type: "ready", session_id: ticket.session_id });
    await vi.advanceTimersByTimeAsync(0);
    expect(controller.getSnapshot().status).toBe("live");
    controller.stop();
  });

  it("gives up after the last attempt and turns the microphone off", async () => {
    vi.useFakeTimers();
    const { ApiError } = await import("@/lib/api/errors");
    const controller = make();
    const first = await startLive(controller);
    createSession.mockRejectedValue(new ApiError("offline", "network"));
    first.onclose!({ code: 1006 });
    await vi.advanceTimersByTimeAsync(30_000);
    expect(controller.getSnapshot()).toMatchObject({
      status: "idle",
      problem: "connection-failed",
    });
    expect(stream.track.stop).toHaveBeenCalled();
  });

  it("an unauthorized close (4401) is not retried", async () => {
    vi.useFakeTimers();
    const controller = make();
    const socket = await startLive(controller);
    socket.onclose!({ code: 4401 });
    await vi.advanceTimersByTimeAsync(20_000);
    expect(createSession).toHaveBeenCalledTimes(1);
    expect(controller.getSnapshot().problem).toBe("session-ended");
    expect(stream.track.stop).toHaveBeenCalled();
  });

  it("sign-out / workspace switch (endAllVoiceSessions) and pagehide close the session", async () => {
    const a = make();
    const socketA = await startLive(a);
    endAllVoiceSessions();
    expect(socketA.close).toHaveBeenCalled();
    expect(a.getSnapshot().status).toBe("idle");

    const b = make();
    await startLive(b);
    window.dispatchEvent(new Event("pagehide"));
    expect(b.getSnapshot().status).toBe("idle");
    expect(stream.track.stop).toHaveBeenCalled();
  });

  it("stopping while the permission prompt is open releases the stream when it resolves", async () => {
    let resolve!: (value: FakeStream) => void;
    getUserMedia.mockReturnValueOnce(new Promise<FakeStream>((r) => (resolve = r)));
    const controller = make();
    const started = controller.start({ mode: "ask", voice: null });
    controller.stop();
    resolve(stream);
    await started;
    expect(stream.track.stop).toHaveBeenCalled();
    expect(sockets).toHaveLength(0);
    expect(controller.getSnapshot().status).toBe("idle");
  });
});
