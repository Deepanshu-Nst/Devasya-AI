import { describe, expect, it } from "vitest";

// The AudioWorklet's pure logic is a plain ES module served from /public/worklets.
interface CoreModule {
  FRAME_SAMPLES: number;
  Resampler: new (
    inputRate: number,
    outputRate?: number,
  ) => { process(input: Float32Array): Float32Array };
  floatToPcm16(input: Float32Array): Int16Array;
  EnergyVad: new (options?: {
    sensitivity?: number;
    startFrames?: number;
    hangoverFrames?: number;
  }) => {
    update(rms: number): { speaking: boolean; event: "start" | "end" | null; level: number };
    setSensitivity(value: number): void;
  };
  CaptureCore: new (options: { inputRate: number; sensitivity?: number }) => {
    push(
      block: Float32Array,
    ): { pcm: Int16Array; level: number; speaking: boolean; event: string | null }[];
  };
  thresholdDb(sensitivity: number): number;
}
const coreUrl: string = "../../../public/worklets/capture-core.js";
const core = (await import(/* @vite-ignore */ coreUrl)) as CoreModule;

function sine(rate: number, seconds: number, freq: number, amplitude: number): Float32Array {
  const out = new Float32Array(Math.round(rate * seconds));
  for (let i = 0; i < out.length; i += 1)
    out[i] = amplitude * Math.sin((2 * Math.PI * freq * i) / rate);
  return out;
}

describe("Resampler", () => {
  it("downsamples 48 kHz to 16 kHz (3:1) and keeps a DC level", () => {
    const out = new core.Resampler(48000).process(new Float32Array(480).fill(0.25));
    expect(out.length).toBe(160);
    expect(out.every((v) => Math.abs(v - 0.25) < 1e-6)).toBe(true);
  });

  it("handles fractional ratios (44.1 kHz) with the right output count across blocks", () => {
    const resampler = new core.Resampler(44100);
    let total = 0;
    for (let i = 0; i < 100; i += 1) total += resampler.process(new Float32Array(128)).length;
    expect(Math.abs(total - (100 * 128 * 16000) / 44100)).toBeLessThanOrEqual(1);
  });

  it("passes 16 kHz audio through unchanged", () => {
    const input = Float32Array.from([0.1, -0.2, 0.3]);
    expect(Array.from(new core.Resampler(16000).process(input))).toEqual(Array.from(input));
  });
});

describe("floatToPcm16", () => {
  it("scales, rounds and clamps", () => {
    const out = core.floatToPcm16(Float32Array.from([0, 0.5, -0.5, 1, -1, 2, -2]));
    expect(Array.from(out)).toEqual([0, 16384, -16384, 32767, -32768, 32767, -32768]);
  });
});

describe("EnergyVad", () => {
  const loud = 0.1; // -20 dBFS
  const quiet = 0.0005; // -66 dBFS

  it("needs consecutive loud frames to start and a hangover to end", () => {
    const vad = new core.EnergyVad({ startFrames: 3, hangoverFrames: 4 });
    const events: (string | null)[] = [];
    for (let i = 0; i < 5; i += 1) events.push(vad.update(loud).event);
    expect(events).toEqual([null, null, "start", null, null]);
    const ends: (string | null)[] = [];
    for (let i = 0; i < 4; i += 1) ends.push(vad.update(quiet).event);
    expect(ends).toEqual([null, null, null, "end"]);
  });

  it("bridges short pauses inside the hangover and ignores clicks", () => {
    const vad = new core.EnergyVad({ startFrames: 3, hangoverFrames: 4 });
    vad.update(loud);
    vad.update(loud);
    expect(vad.update(quiet).speaking).toBe(false);
    for (let i = 0; i < 3; i += 1) vad.update(loud);
    expect(vad.update(quiet).speaking).toBe(true);
    expect(vad.update(loud).speaking).toBe(true);
  });

  it("higher sensitivity lowers the threshold", () => {
    expect(core.thresholdDb(1)).toBeLessThan(core.thresholdDb(0));
    const faint = 0.01; // -40 dBFS
    const low = new core.EnergyVad({ sensitivity: 0, startFrames: 1 });
    const high = new core.EnergyVad({ sensitivity: 1, startFrames: 1 });
    expect(low.update(faint).speaking).toBe(false);
    expect(high.update(faint).speaking).toBe(true);
    low.setSensitivity(1);
    expect(low.update(faint).speaking).toBe(true);
  });

  it("reports a 0..1 level", () => {
    const vad = new core.EnergyVad();
    expect(vad.update(0).level).toBe(0);
    expect(vad.update(0.5).level).toBeGreaterThan(0.8);
    expect(vad.update(1).level).toBeLessThanOrEqual(1);
  });
});

describe("CaptureCore", () => {
  it("produces 20 ms / 320-sample frames from 48 kHz render quanta", () => {
    const capture = new core.CaptureCore({ inputRate: 48000 });
    const input = sine(48000, 1, 440, 0.3);
    const frames: ReturnType<typeof capture.push> = [];
    for (let i = 0; i + 128 <= input.length; i += 128)
      frames.push(...capture.push(input.subarray(i, i + 128)));
    expect(core.FRAME_SAMPLES).toBe(320);
    expect(Math.abs(frames.length - 50)).toBeLessThanOrEqual(1);
    expect(frames.every((f) => f.pcm.length === 320)).toBe(true);
    expect(frames.at(-1)!.speaking).toBe(true);
    expect(frames.some((f) => f.event === "start")).toBe(true);
  });

  it("keeps silence silent", () => {
    const capture = new core.CaptureCore({ inputRate: 16000 });
    const frames = capture.push(new Float32Array(3200));
    expect(frames).toHaveLength(10);
    expect(frames.every((f) => !f.speaking && f.pcm.every((s) => s === 0))).toBe(true);
  });
});
