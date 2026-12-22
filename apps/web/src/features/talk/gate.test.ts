import { describe, expect, it } from "vitest";

import { shouldBargeIn, shouldSendFrame, silenceFrame, type GateState } from "./gate";

const handsFree: GateState = { mode: "hands-free", muted: false, pttHeld: false };
const ptt: GateState = { mode: "push-to-talk", muted: false, pttHeld: false };

describe("shouldSendFrame", () => {
  it("hands-free sends unless muted", () => {
    expect(shouldSendFrame(handsFree)).toBe(true);
    expect(shouldSendFrame({ ...handsFree, muted: true })).toBe(false);
  });

  it("push-to-talk sends only while held and not muted", () => {
    expect(shouldSendFrame(ptt)).toBe(false);
    expect(shouldSendFrame({ ...ptt, pttHeld: true })).toBe(true);
    expect(shouldSendFrame({ ...ptt, pttHeld: true, muted: true })).toBe(false);
  });
});

describe("shouldBargeIn", () => {
  const base = {
    ...handsFree,
    speechStart: true,
    phase: "speaking" as const,
    playbackActive: true,
  };

  it("fires when speech starts while Devasya is speaking or thinking", () => {
    expect(shouldBargeIn(base)).toBe(true);
    expect(shouldBargeIn({ ...base, phase: "thinking", playbackActive: false })).toBe(true);
  });

  it("fires for leftover playback even after the turn ended", () => {
    expect(shouldBargeIn({ ...base, phase: "listening" })).toBe(true);
  });

  it("does not fire when nothing is playing or the turn is idle", () => {
    expect(shouldBargeIn({ ...base, phase: "listening", playbackActive: false })).toBe(false);
  });

  it("does not fire without a speech start, while muted, or in push-to-talk without the key", () => {
    expect(shouldBargeIn({ ...base, speechStart: false })).toBe(false);
    expect(shouldBargeIn({ ...base, muted: true })).toBe(false);
    expect(shouldBargeIn({ ...base, ...ptt })).toBe(false);
    expect(shouldBargeIn({ ...base, ...ptt, pttHeld: true })).toBe(true);
  });
});

describe("silenceFrame", () => {
  it("is 20 ms of PCM16 silence at 16 kHz", () => {
    const frame = silenceFrame();
    expect(frame.byteLength).toBe(640);
    expect(new Uint8Array(frame).every((b) => b === 0)).toBe(true);
  });
});
