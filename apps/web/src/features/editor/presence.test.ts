import { describe, expect, it } from "vitest";
import { derivePresence, type AwarenessLike } from "./presence";

function awareness(states: [number, Record<string, unknown>][], clientID = 1): AwarenessLike {
  return { clientID, getStates: () => new Map(states) };
}

describe("derivePresence", () => {
  it("excludes self by client id and user id", () => {
    const a = awareness([
      [1, { user: { id: "me", name: "Me", color: "red" } }],
      [2, { user: { id: "me", name: "Me (tab 2)", color: "red" } }],
      [3, { user: { id: "u3", name: "Ana", color: "blue" } }],
    ]);
    expect(derivePresence(a, "me")).toEqual([{ id: "u3", name: "Ana", color: "blue" }]);
  });

  it("dedupes by user id and ignores malformed states", () => {
    const a = awareness([
      [2, { user: { id: "u2", name: "Bo", color: "green" } }],
      [3, { user: { id: "u2", name: "Bo", color: "green" } }],
      [4, {}],
      [5, { user: { name: "no id" } }],
      [6, { user: "nope" }],
    ]);
    expect(derivePresence(a, "me")).toHaveLength(1);
  });

  it("falls back to a derived color and default name", () => {
    const [user] = derivePresence(awareness([[2, { user: { id: "u2" } }]]), "me");
    expect(user?.name).toBe("Someone");
    expect(user?.color).toMatch(/^hsl\(/);
  });
});
