import { describe, expect, it } from "vitest";
import { colorForUserId } from "./user-color";

describe("colorForUserId", () => {
  it("is deterministic and a valid hsl color", () => {
    const id = "6f1c2f0e-1b0a-4b53-9d3a-0d6c1e6a7a11";
    expect(colorForUserId(id)).toBe(colorForUserId(id));
    expect(colorForUserId(id)).toMatch(/^hsl\(\d{1,3} 65% 45%\)$/);
  });

  it("spreads different ids across colors", () => {
    const colors = new Set(Array.from({ length: 100 }, (_, i) => colorForUserId(`user-${i}`)));
    expect(colors.size).toBeGreaterThan(6);
  });
});
