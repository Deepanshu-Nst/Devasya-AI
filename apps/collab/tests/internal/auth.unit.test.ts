import { describe, expect, it } from "vitest";
import { JtiCache, REPLAY_WINDOW_MS } from "../../src/internal/auth.js";

describe("JtiCache", () => {
  it("accepts a jti once within the replay window and again after it", () => {
    let now = 1_000_000;
    const cache = new JtiCache(() => now);
    expect(cache.claim("a")).toBe(true);
    expect(cache.claim("a")).toBe(false);
    expect(cache.claim("b")).toBe(true);
    now += REPLAY_WINDOW_MS - 1;
    expect(cache.claim("a")).toBe(false);
    now += 2;
    expect(cache.claim("a")).toBe(true);
  });
});
