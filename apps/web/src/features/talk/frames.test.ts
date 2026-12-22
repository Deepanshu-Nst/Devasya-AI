import { describe, expect, it } from "vitest";

import { buildAudioFrame, HEADER_SIZE, parseAudioFrame } from "./frames";

describe("parseAudioFrame", () => {
  it("reads the 12-byte header (big-endian ids) and PCM16LE samples", () => {
    const pcm = Int16Array.from([0, 16384, -16384, 32767, -32768]);
    const frame = parseAudioFrame(buildAudioFrame(0x01020304, 7, pcm));
    expect(frame).not.toBeNull();
    expect(frame!.turnId).toBe(0x01020304);
    expect(frame!.seq).toBe(7);
    expect(Array.from(frame!.samples)).toEqual([0, 0.5, -0.5, 32767 / 32768, -1]);
  });

  it("matches the documented byte layout", () => {
    const bytes = new Uint8Array(buildAudioFrame(1, 2, Int16Array.from([1])));
    expect(HEADER_SIZE).toBe(12);
    expect(Array.from(bytes.subarray(0, 12))).toEqual([0x44, 0x56, 1, 1, 0, 0, 0, 1, 0, 0, 0, 2]);
    expect(Array.from(bytes.subarray(12))).toEqual([1, 0]);
  });

  it("accepts a header-only frame (no samples)", () => {
    expect(parseAudioFrame(buildAudioFrame(3, 0, new Int16Array(0)))?.samples.length).toBe(0);
  });

  it("rejects short, wrong-magic, wrong-version and wrong-kind frames", () => {
    expect(parseAudioFrame(new ArrayBuffer(11))).toBeNull();
    for (const [index, value] of [
      [0, 0x58],
      [1, 0x58],
      [2, 2],
      [3, 2],
    ] as const) {
      const bytes = new Uint8Array(buildAudioFrame(1, 1, Int16Array.from([1, 2])));
      bytes[index] = value;
      expect(parseAudioFrame(bytes.buffer)).toBeNull();
    }
  });

  it("ignores a trailing odd byte", () => {
    const bytes = new Uint8Array(HEADER_SIZE + 3);
    bytes.set(new Uint8Array(buildAudioFrame(1, 1, new Int16Array(0))), 0);
    expect(parseAudioFrame(bytes.buffer)?.samples.length).toBe(1);
  });
});
