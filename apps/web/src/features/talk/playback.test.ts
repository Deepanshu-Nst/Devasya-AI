import { describe, expect, it, vi } from "vitest";

import { PlaybackQueue, type PlaybackContext, type SourceLike } from "./playback";

class FakeSource implements SourceLike {
  buffer: unknown = null;
  onended: (() => void) | null = null;
  startedAt: number | null = null;
  stopped = false;
  connect() {
    return undefined;
  }
  start(when = 0) {
    this.startedAt = when;
  }
  stop() {
    this.stopped = true;
  }
}

function makeContext() {
  const sources: FakeSource[] = [];
  const ctx = {
    currentTime: 10,
    destination: {},
    createBuffer: (_channels: number, length: number, rate: number) => ({
      duration: length / rate,
      copyToChannel: () => undefined,
    }),
    createBufferSource: () => {
      const source = new FakeSource();
      sources.push(source);
      return source;
    },
  } satisfies PlaybackContext & { currentTime: number };
  return { ctx, sources };
}

const chunk = (seconds: number, rate = 24000) =>
  new Float32Array(Math.round(seconds * rate)).fill(0.1);

describe("PlaybackQueue", () => {
  it("schedules chunks back to back (gapless)", () => {
    const { ctx, sources } = makeContext();
    const queue = new PlaybackQueue(ctx, 24000);
    queue.beginTurn(1);
    expect(queue.enqueue(1, 0, chunk(0.1))).toBe(true);
    expect(queue.enqueue(1, 1, chunk(0.2))).toBe(true);
    expect(queue.enqueue(1, 2, chunk(0.1))).toBe(true);
    const [a, b, c] = sources;
    expect(b!.startedAt!).toBeCloseTo(a!.startedAt! + 0.1, 6);
    expect(c!.startedAt!).toBeCloseTo(b!.startedAt! + 0.2, 6);
    expect(queue.active).toBe(true);
  });

  it("restarts at the audio clock after an underrun", () => {
    const { ctx, sources } = makeContext();
    const queue = new PlaybackQueue(ctx, 24000);
    queue.beginTurn(1);
    queue.enqueue(1, 0, chunk(0.1));
    ctx.currentTime = 20;
    queue.enqueue(1, 1, chunk(0.1));
    expect(sources[1]!.startedAt!).toBeGreaterThanOrEqual(20);
  });

  it("drops chunks whose turn id is not the current turn", () => {
    const { ctx, sources } = makeContext();
    const queue = new PlaybackQueue(ctx, 24000);
    expect(queue.enqueue(1, 0, chunk(0.1))).toBe(false); // no turn yet
    queue.beginTurn(2);
    expect(queue.enqueue(1, 0, chunk(0.1))).toBe(false); // old turn
    expect(queue.enqueue(3, 0, chunk(0.1))).toBe(false); // future turn
    expect(queue.enqueue(2, 0, chunk(0.1))).toBe(true);
    expect(sources).toHaveLength(1);
  });

  it("drops duplicate and out-of-order sequence numbers and empty chunks", () => {
    const { ctx, sources } = makeContext();
    const queue = new PlaybackQueue(ctx, 24000);
    queue.beginTurn(1);
    expect(queue.enqueue(1, 5, chunk(0.1))).toBe(true);
    expect(queue.enqueue(1, 5, chunk(0.1))).toBe(false);
    expect(queue.enqueue(1, 4, chunk(0.1))).toBe(false);
    expect(queue.enqueue(1, 6, new Float32Array(0))).toBe(false);
    expect(sources).toHaveLength(1);
  });

  it("flush stops every source at once and resets the schedule", () => {
    const { ctx, sources } = makeContext();
    const queue = new PlaybackQueue(ctx, 24000);
    queue.beginTurn(1);
    queue.enqueue(1, 0, chunk(0.5));
    queue.enqueue(1, 1, chunk(0.5));
    queue.flush();
    expect(sources.every((s) => s.stopped)).toBe(true);
    expect(queue.active).toBe(false);
    queue.enqueue(1, 2, chunk(0.1));
    expect(sources[2]!.startedAt!).toBeLessThan(ctx.currentTime + 0.5);
  });

  it("interrupt flushes and rejects late audio of the interrupted turn", () => {
    const { ctx, sources } = makeContext();
    const queue = new PlaybackQueue(ctx, 24000);
    queue.beginTurn(1);
    queue.enqueue(1, 0, chunk(0.5));
    queue.interrupt();
    expect(sources[0]!.stopped).toBe(true);
    expect(queue.enqueue(1, 1, chunk(0.5))).toBe(false);
    expect(queue.turnId).toBeNull();
  });

  it("a new turn flushes the previous turn's queue", () => {
    const { ctx, sources } = makeContext();
    const queue = new PlaybackQueue(ctx, 24000);
    queue.beginTurn(1);
    queue.enqueue(1, 0, chunk(0.5));
    queue.beginTurn(2);
    expect(sources[0]!.stopped).toBe(true);
    expect(queue.enqueue(2, 0, chunk(0.1))).toBe(true);
    queue.beginTurn(2); // same turn again: nothing is flushed
    expect(sources[1]!.stopped).toBe(false);
  });

  it("onended removes finished sources", () => {
    const { ctx, sources } = makeContext();
    const onChange = vi.fn();
    const queue = new PlaybackQueue(ctx, 24000, onChange);
    queue.beginTurn(1);
    queue.enqueue(1, 0, chunk(0.1));
    sources[0]!.onended?.();
    expect(queue.active).toBe(false);
    expect(onChange).toHaveBeenCalled();
  });

  describe("replay last response", () => {
    it("keeps only a completed turn and replays it from memory", () => {
      const { ctx, sources } = makeContext();
      const queue = new PlaybackQueue(ctx, 24000);
      queue.beginTurn(1);
      queue.enqueue(1, 0, chunk(0.1));
      queue.enqueue(1, 1, chunk(0.1));
      expect(queue.hasReplay).toBe(false);
      queue.completeTurn(1);
      expect(queue.hasReplay).toBe(true);
      queue.flush();
      expect(queue.replayLast()).toBe(true);
      expect(sources.length).toBe(4);
    });

    it("does not keep an interrupted turn", () => {
      const { ctx } = makeContext();
      const queue = new PlaybackQueue(ctx, 24000);
      queue.beginTurn(1);
      queue.enqueue(1, 0, chunk(0.1));
      queue.interrupt();
      queue.completeTurn(1);
      expect(queue.hasReplay).toBe(false);
      expect(queue.replayLast()).toBe(false);
    });

    it("replay is stopped by a new turn, and clear() drops the buffer", () => {
      const { ctx, sources } = makeContext();
      const queue = new PlaybackQueue(ctx, 24000);
      queue.beginTurn(1);
      queue.enqueue(1, 0, chunk(0.1));
      queue.completeTurn(1);
      queue.replayLast();
      const replaying = sources.at(-1)!;
      queue.beginTurn(2);
      expect(replaying.stopped).toBe(true);
      queue.clear();
      expect(queue.hasReplay).toBe(false);
    });
  });
});
