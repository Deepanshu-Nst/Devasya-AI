export type InputMode = "push-to-talk" | "hands-free";
export type TurnPhase = "listening" | "thinking" | "speaking";

/** Server endpointing needs ~700 ms of silence after speech; sent as fast zero frames. */
export const PTT_RELEASE_SILENCE_FRAMES = 45;
export const FRAME_MS = 20;

export interface GateState {
  mode: InputMode;
  muted: boolean;
  pttHeld: boolean;
}

/** Whether a captured microphone frame may leave the browser. */
export function shouldSendFrame(gate: GateState): boolean {
  if (gate.muted) return false;
  return gate.mode === "hands-free" || gate.pttHeld;
}

export interface BargeInInput extends GateState {
  /** The local VAD just crossed into speech. */
  speechStart: boolean;
  phase: TurnPhase;
  playbackActive: boolean;
}

/**
 * Local barge-in: speech starts while Devasya is thinking or speaking. Only when the
 * microphone is actually being listened to (not muted, and held in push-to-talk).
 */
export function shouldBargeIn(input: BargeInInput): boolean {
  if (!input.speechStart) return false;
  if (!shouldSendFrame(input)) return false;
  return input.phase !== "listening" || input.playbackActive;
}

/** Zero PCM16 frame of 20 ms at 16 kHz. */
export function silenceFrame(): ArrayBuffer {
  return new ArrayBuffer(320 * 2);
}
