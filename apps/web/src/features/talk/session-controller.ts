import { ApiError } from "@/lib/api/errors";
import type { VoiceMode, VoiceSessionTicket } from "@/lib/api/voice-schemas";

import { parseAudioFrame } from "./frames";
import {
  shouldBargeIn,
  shouldSendFrame,
  silenceFrame,
  PTT_RELEASE_SILENCE_FRAMES,
  type InputMode,
} from "./gate";
import { PlaybackQueue } from "./playback";
import { parseServerMessage, type ClientMessage, type VoiceAckOutcome } from "./protocol";
import { registerVoiceSession } from "./session-registry";
import {
  INITIAL_TALK_STATE,
  isSessionOpen,
  talkReducer,
  type SessionProblem,
  type TalkAction,
  type TalkState,
} from "./state";
import {
  backoffMs,
  classifyMicError,
  FrameSender,
  isFatalClose,
  isReconnectableEnd,
  resolveWsUrl,
} from "./transport";

export interface ControllerDeps {
  workspaceId: string;
  apiBase: string;
  workletUrl: string;
  createSession(mode: VoiceMode, conversationId: string | null): Promise<VoiceSessionTicket>;
  /** Injectable for tests. */
  getUserMedia?: (constraints: MediaStreamConstraints) => Promise<MediaStream>;
  WebSocketCtor?: typeof WebSocket;
}

interface StartOptions {
  mode: VoiceMode;
  voice: string | null;
  /**
   * V0/V1: the chat conversation the session continues. `undefined` keeps the conversation
   * of an earlier session (the standalone behaviour); `null` starts a new one.
   */
  conversationId?: string | null;
  /**
   * The chat routes each final transcript itself (answer, save, task) through
   * `routeTranscript`/`acknowledge`; the server never auto-submits.
   */
  clientRouting?: boolean;
}

const READY_TIMEOUT_MS = 8000;

class FatalSessionError extends Error {
  constructor(readonly problem: SessionProblem) {
    super(problem);
  }
}

/** Problem for errors that retrying cannot fix; null for transient (network/5xx) errors. */
function fatalProblem(error: unknown): SessionProblem | null {
  if (error instanceof FatalSessionError) return error.problem;
  if (error instanceof ApiError) {
    if (error.code === "voice_not_configured") return "not-configured";
    if (error.code === "too_many_sessions" || error.code === "rate_limited") return "busy";
    if (error.kind !== "network" && (error.status ?? 500) < 500) return "connection-failed";
  }
  return null;
}

/**
 * One voice session: microphone -> AudioWorklet -> WebSocket, and WebSocket -> playback.
 * Owns every resource (tracks, context, socket) and releases all of them in `teardown`.
 * Audio only ever lives in memory: nothing here writes audio to storage, logs or telemetry.
 */
export class VoiceSessionController {
  private state: TalkState = INITIAL_TALK_STATE;
  private readonly listeners = new Set<() => void>();
  private generation = 0;
  private voice: string | null = null;
  private clientRouting = false;
  private stream: MediaStream | null = null;
  private context: AudioContext | null = null;
  private node: AudioWorkletNode | null = null;
  private socket: WebSocket | null = null;
  private sender: FrameSender | null = null;
  private playback: PlaybackQueue | null = null;
  private socketReady = false;
  private reconnectTimer: ReturnType<typeof setTimeout> | undefined;
  private unregister: (() => void) | null = null;
  private frameCount = 0;
  private sensitivity = 0.5;
  private readonly pageHide = () => this.stop();

  constructor(private readonly deps: ControllerDeps) {}

  // ---- store -------------------------------------------------------------------------

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  getSnapshot = (): TalkState => this.state;

  private dispatch(action: TalkAction): void {
    const next = talkReducer(this.state, action);
    if (next === this.state) return;
    this.state = next;
    for (const listener of [...this.listeners]) listener();
  }

  // ---- lifecycle ---------------------------------------------------------------------

  /** Must be called from a user gesture (the "Start voice session" click). */
  async start(options: StartOptions): Promise<void> {
    if (this.state.status !== "idle") return;
    const generation = ++this.generation;
    this.voice = options.voice;
    this.clientRouting = options.clientRouting ?? false;
    this.dispatch({ type: "reset-session" });
    this.dispatch({ type: "mode", mode: options.mode });
    if (options.conversationId !== undefined) {
      this.dispatch({ type: "conversation", conversationId: options.conversationId });
    }
    this.dispatch({ type: "status", status: "requesting-mic" });
    try {
      await this.openMicrophone(generation);
      this.dispatch({ type: "status", status: "connecting" });
      await this.connect(generation);
      if (generation !== this.generation) return;
      this.unregister = registerVoiceSession(() => this.stop());
      window.addEventListener("pagehide", this.pageHide);
    } catch (error) {
      if (generation !== this.generation) return;
      const problem = fatalProblem(error) ?? "connection-failed";
      this.teardown();
      this.dispatch({ type: "problem", problem });
    }
  }

  /** The user (or the app: route change, sign-out, workspace switch) ends the session. */
  stop(): void {
    this.generation += 1;
    if (this.socket && this.socket.readyState === WebSocket.OPEN && this.socketReady) {
      this.sendJson({ type: "end" });
    }
    this.teardown();
  }

  private teardown(): void {
    clearTimeout(this.reconnectTimer);
    this.reconnectTimer = undefined;
    window.removeEventListener("pagehide", this.pageHide);
    this.unregister?.();
    this.unregister = null;
    this.socketReady = false;
    const socket = this.socket;
    this.socket = null;
    this.sender = null;
    if (socket) {
      socket.onopen = socket.onmessage = socket.onclose = socket.onerror = null;
      try {
        socket.close(1000);
      } catch {
        // Already closed.
      }
    }
    const node = this.node;
    this.node = null;
    if (node) {
      node.port.onmessage = null;
      node.disconnect();
      node.port.close();
    }
    const stream = this.stream;
    this.stream = null;
    if (stream) for (const track of stream.getTracks()) track.stop();
    this.playback?.clear();
    this.playback = null;
    const context = this.context;
    this.context = null;
    if (context && context.state !== "closed") void context.close().catch(() => undefined);
    this.dispatch({ type: "status", status: "idle" });
  }

  // ---- microphone --------------------------------------------------------------------

  private async openMicrophone(generation: number): Promise<void> {
    const getUserMedia =
      this.deps.getUserMedia ??
      (typeof navigator !== "undefined" && navigator.mediaDevices?.getUserMedia
        ? navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices)
        : null);
    if (!getUserMedia || typeof AudioContext === "undefined")
      throw new FatalSessionError("unsupported");
    let stream: MediaStream;
    try {
      stream = await getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
          channelCount: 1,
        },
      });
    } catch (error) {
      throw new FatalSessionError(classifyMicError(error));
    }
    if (generation !== this.generation) {
      for (const track of stream.getTracks()) track.stop();
      throw new FatalSessionError("mic-failed");
    }
    this.stream = stream;
    for (const track of stream.getTracks()) {
      track.addEventListener("ended", () => {
        if (this.stream === stream) {
          this.stop();
          this.dispatch({ type: "problem", problem: "mic-failed" });
        }
      });
    }
    try {
      const context = new AudioContext({ latencyHint: "interactive" });
      this.context = context;
      await context.audioWorklet.addModule(this.deps.workletUrl);
      if (generation !== this.generation) throw new FatalSessionError("mic-failed");
      const source = context.createMediaStreamSource(stream);
      const node = new AudioWorkletNode(context, "devasya-capture", {
        numberOfInputs: 1,
        numberOfOutputs: 1,
        outputChannelCount: [1],
        processorOptions: { sensitivity: this.sensitivity },
      });
      node.port.onmessage = (event: MessageEvent<FrameMessage>) => this.onCaptureFrame(event.data);
      // The worklet is a sink: route it through a muted gain so the graph keeps pulling it.
      const mute = context.createGain();
      mute.gain.value = 0;
      source.connect(node);
      node.connect(mute);
      mute.connect(context.destination);
      this.node = node;
      await context.resume();
    } catch (error) {
      if (error instanceof FatalSessionError) throw error;
      throw new FatalSessionError("mic-failed");
    }
  }

  private applyTrackEnabled(): void {
    for (const track of this.stream?.getAudioTracks() ?? []) track.enabled = !this.state.muted;
  }

  // ---- socket ------------------------------------------------------------------------

  private async connect(generation: number): Promise<void> {
    const ticket = await this.deps.createSession(this.state.mode, this.state.conversationId);
    if (generation !== this.generation) throw new FatalSessionError("mic-failed");
    const url = resolveWsUrl(ticket.ws_url, this.deps.apiBase);
    if (!url) throw new FatalSessionError("connection-failed");
    const context = this.context;
    if (!context) throw new FatalSessionError("mic-failed");
    this.playback?.clear();
    this.playback = new PlaybackQueue(context as never, ticket.audio_out.sample_rate, () =>
      this.dispatch({ type: "replay-available", available: this.playback?.hasReplay ?? false }),
    );
    const Ctor = this.deps.WebSocketCtor ?? WebSocket;
    await new Promise<void>((resolve, reject) => {
      const socket = new Ctor(url);
      socket.binaryType = "arraybuffer";
      this.socket = socket;
      this.socketReady = false;
      const timer = setTimeout(() => {
        reject(new FatalSessionError("connection-failed"));
      }, READY_TIMEOUT_MS);
      const fail = (error: Error) => {
        clearTimeout(timer);
        socket.onclose = socket.onmessage = socket.onopen = null;
        try {
          socket.close();
        } catch {
          // Already closed.
        }
        reject(error);
      };
      socket.onopen = () => {
        // The ticket travels in the first message, never in the URL.
        socket.send(
          JSON.stringify({ type: "auth", ticket: ticket.ticket } satisfies ClientMessage),
        );
      };
      socket.onmessage = (event: MessageEvent) => {
        if (typeof event.data === "string") {
          const message = parseServerMessage(event.data);
          if (message?.type === "ready") {
            clearTimeout(timer);
            this.socketReady = true;
            this.sender = new FrameSender(socket, () =>
              this.dispatch({
                type: "notice",
                tone: "warning",
                text: "The connection is too slow to keep up. Some audio was dropped.",
              }),
            );
            socket.onmessage = (e: MessageEvent) => this.onSocketMessage(e);
            this.onReady();
            resolve();
            return;
          }
          if (message?.type === "error") {
            fail(new FatalSessionError("connection-failed"));
            return;
          }
        }
      };
      socket.onclose = () => fail(new FatalSessionError("connection-failed"));
      socket.onerror = () => undefined;
    });
    if (generation !== this.generation) return;
    const socket = this.socket as WebSocket | null;
    if (socket) {
      socket.onclose = (event: CloseEvent) => this.onSocketClose(generation, event.code);
    }
  }

  private onReady(): void {
    this.dispatch({ type: "status", status: "live" });
    this.sendConfig();
    if (this.state.muted) this.sendJson({ type: "mute" });
    this.applyTrackEnabled();
  }

  private sendConfig(): void {
    this.sendJson({
      type: "config",
      hands_free: this.state.inputMode === "hands-free",
      mode: this.state.mode,
      ...(this.voice ? { voice: this.voice } : {}),
      ...(this.clientRouting ? { client_routing: true } : {}),
    });
  }

  private sendJson(message: ClientMessage): void {
    const socket = this.socket;
    if (socket && socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify(message));
  }

  private onSocketClose(generation: number, code: number): void {
    if (generation !== this.generation) return;
    this.socketReady = false;
    this.socket = null;
    this.sender = null;
    if (
      isFatalClose(code) ||
      (this.state.endedReason !== null && !isReconnectableEnd(this.state.endedReason))
    ) {
      this.teardown();
      this.dispatch({ type: "problem", problem: "session-ended" });
      return;
    }
    this.scheduleReconnect(generation, 0);
  }

  /** Network loss: keep the microphone as it is, fetch a new ticket, retry with backoff. */
  private scheduleReconnect(generation: number, attempt: number): void {
    this.playback?.interrupt();
    this.dispatch({ type: "turn-reset" });
    this.dispatch({ type: "status", status: "reconnecting" });
    const delay = backoffMs(attempt);
    if (delay === null) {
      this.teardown();
      this.dispatch({ type: "problem", problem: "connection-failed" });
      return;
    }
    this.reconnectTimer = setTimeout(() => {
      if (generation !== this.generation) return;
      this.connect(generation).then(
        () => {
          if (generation === this.generation) {
            this.dispatch({ type: "notice", tone: "info", text: "Reconnected." });
          }
        },
        (error: unknown) => {
          if (generation !== this.generation) return;
          const problem = fatalProblem(error);
          if (problem !== null && problem !== "connection-failed") {
            this.teardown();
            this.dispatch({ type: "problem", problem });
            return;
          }
          if (error instanceof ApiError && problem === "connection-failed") {
            this.teardown();
            this.dispatch({ type: "problem", problem });
            return;
          }
          this.scheduleReconnect(generation, attempt + 1);
        },
      );
    }, delay);
  }

  private onSocketMessage(event: MessageEvent): void {
    if (typeof event.data !== "string") {
      if (event.data instanceof ArrayBuffer) this.onAudio(event.data);
      return;
    }
    const message = parseServerMessage(event.data);
    if (!message) return;
    const playback = this.playback;
    switch (message.type) {
      case "turn.started":
        playback?.beginTurn(message.turn_id);
        break;
      case "turn.interrupted":
        playback?.interrupt();
        break;
      case "tts.end":
        playback?.completeTurn(message.turn_id);
        break;
      default:
        break;
    }
    this.dispatch({ type: "server", message });
    if (message.type === "session.ended") {
      const reason = message.reason;
      if (!isReconnectableEnd(reason)) {
        this.generation += 1;
        this.teardown();
        if (reason !== "client_end") this.dispatch({ type: "problem", problem: "session-ended" });
      }
    }
  }

  private onAudio(data: ArrayBuffer): void {
    const frame = parseAudioFrame(data);
    if (!frame || !this.playback) return;
    void this.context?.resume();
    this.playback.enqueue(frame.turnId, frame.seq, frame.samples);
  }

  // ---- capture frames ----------------------------------------------------------------

  private onCaptureFrame(frame: FrameMessage): void {
    this.frameCount += 1;
    const state = this.state;
    if (state.status !== "live" && state.status !== "reconnecting") return;
    if (!state.muted && (frame.speaking !== state.localSpeaking || this.frameCount % 3 === 0)) {
      this.dispatch({ type: "local-vad", speaking: frame.speaking, level: frame.level });
    }
    const gate = { mode: state.inputMode, muted: state.muted, pttHeld: state.pttHeld };
    if (
      frame.event === "start" &&
      shouldBargeIn({
        ...gate,
        speechStart: true,
        phase: state.phase,
        playbackActive: this.playback?.active ?? false,
      })
    ) {
      this.interrupt();
    }
    if (this.socketReady && shouldSendFrame(gate)) this.sender?.send(frame.pcm);
  }

  // ---- user controls -----------------------------------------------------------------

  /** Stop playback at once, cancel the running turn on the server. */
  interrupt(): void {
    this.playback?.interrupt();
    const turnId = this.state.currentTurnId;
    if (turnId !== null) {
      this.dispatch({
        type: "server",
        message: { type: "turn.interrupted", turn_id: turnId, reason: "local" },
      });
    }
    this.sendJson({ type: "interrupt" });
  }

  cancelRun(): void {
    this.sendJson({ type: "cancel" });
  }

  setMode(mode: VoiceMode): void {
    this.dispatch({ type: "mode", mode });
    if (isSessionOpen(this.state.status)) this.sendConfig();
  }

  setVoice(voice: string | null): void {
    this.voice = voice;
    if (isSessionOpen(this.state.status)) this.sendConfig();
  }

  setInputMode(inputMode: InputMode): void {
    this.dispatch({ type: "input-mode", inputMode });
    if (isSessionOpen(this.state.status)) this.sendConfig();
  }

  setMuted(muted: boolean): void {
    this.dispatch({ type: "muted", muted });
    this.applyTrackEnabled();
    this.sendJson({ type: muted ? "mute" : "unmute" });
  }

  setSensitivity(value: number): void {
    this.sensitivity = value;
    this.node?.port.postMessage({ type: "sensitivity", value });
  }

  setPushToTalk(held: boolean): void {
    const was = this.state.pttHeld;
    if (was === held || this.state.inputMode !== "push-to-talk") return;
    this.dispatch({ type: "ptt", held });
    if (held) {
      if (this.state.phase !== "listening" || this.playback?.active) this.interrupt();
      return;
    }
    // Released: tell the server's endpointer the utterance is over without waiting 700 ms.
    if (this.socketReady && !this.state.muted) {
      for (let i = 0; i < PTT_RELEASE_SILENCE_FRAMES; i += 1) this.sender?.send(silenceFrame());
    }
  }

  submitUtterance(utteranceId: string, text: string): void {
    const trimmed = text.trim();
    if (!trimmed) return;
    this.sendJson({
      type: "turn.submit",
      utterance_id: utteranceId,
      text: trimmed,
      mode: this.state.mode,
    });
    this.dispatch({ type: "draft-sent", utteranceId, text: trimmed });
  }

  /** Client routing: answer this final transcript through the voice Ask pipeline. */
  answerUtterance(utteranceId: string, text: string): void {
    const trimmed = text.trim();
    if (!trimmed) return;
    this.sendJson({ type: "turn.submit", utterance_id: utteranceId, text: trimmed, mode: "ask" });
  }

  /** Client routing: the chat handled the transcript; the server speaks a short confirmation. */
  acknowledge(utteranceId: string, outcome: VoiceAckOutcome): void {
    this.sendJson({ type: "turn.ack", utterance_id: utteranceId, outcome });
  }

  editDraft(text: string): void {
    this.dispatch({ type: "draft-edit", text });
  }

  discardDraft(): void {
    this.dispatch({ type: "draft-discard" });
  }

  decide(action: "approve" | "reject"): void {
    const pending = this.state.pending;
    if (!pending || pending.busy) return;
    this.dispatch({ type: "changeset-busy" });
    this.sendJson({
      type: action,
      changeset_id: pending.changesetId,
      confirmation_id: pending.confirmationId,
    });
  }

  replay(): void {
    void this.context?.resume();
    this.playback?.replayLast();
  }

  dismissNotice(id: number): void {
    this.dispatch({ type: "dismiss-notice", id });
  }
}

interface FrameMessage {
  pcm: ArrayBuffer;
  level: number;
  speaking: boolean;
  event: "start" | "end" | null;
}
