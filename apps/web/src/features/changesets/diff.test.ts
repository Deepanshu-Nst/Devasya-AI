import { describe, expect, it } from "vitest";

import type { DiffEntry } from "@/lib/api/changesets-schemas";

import { blockLabel, describeStats, diffStats, visibleEntries, wordDiff } from "./diff";

const block = (id: string, text: string, type = "paragraph") => ({
  block_id: id,
  type,
  text,
  depth: 0,
  props: {},
});

const entries: DiffEntry[] = [
  { kind: "unchanged", before: block("a", "same"), after: block("a", "same") },
  { kind: "changed", before: block("b", "old text"), after: block("b", "new text") },
  { kind: "added", before: null, after: block("c", "fresh") },
  { kind: "removed", before: block("d", "gone"), after: null },
];

describe("diff helpers", () => {
  it("counts entries by kind and describes them", () => {
    const stats = diffStats(entries);
    expect(stats).toEqual({ added: 1, removed: 1, changed: 1, unchanged: 1 });
    expect(describeStats(stats)).toBe("1 added, 1 changed, 1 removed");
    expect(describeStats({ added: 0, removed: 0, changed: 0, unchanged: 3 })).toBe(
      "No block changes",
    );
  });

  it("hides unchanged blocks unless asked", () => {
    expect(visibleEntries(entries, false).map((e) => e.kind)).toEqual([
      "changed",
      "added",
      "removed",
    ]);
    expect(visibleEntries(entries, true)).toHaveLength(4);
  });

  it("labels blocks", () => {
    expect(blockLabel({ ...block("x", ""), type: "heading", props: { level: 2 } })).toBe(
      "Heading 2",
    );
    expect(blockLabel(block("x", "", "bulletListItem"))).toBe("Bullet");
    expect(blockLabel(block("x", "", "custom"))).toBe("custom");
  });
});

describe("wordDiff", () => {
  it("returns a single same part for equal text and nothing for empty", () => {
    expect(wordDiff("a b", "a b")).toEqual([{ kind: "same", text: "a b" }]);
    expect(wordDiff("", "")).toEqual([]);
  });

  it("marks replaced words", () => {
    const parts = wordDiff("the quick fox", "the slow fox");
    expect(parts.filter((p) => p.kind === "removed").map((p) => p.text)).toEqual(["quick"]);
    expect(parts.filter((p) => p.kind === "added").map((p) => p.text)).toEqual(["slow"]);
    expect(parts.map((p) => p.text).join("")).toContain("the ");
  });

  it("reconstructs both sides from the parts", () => {
    const before = "alpha beta gamma delta";
    const after = "alpha gamma epsilon delta";
    const parts = wordDiff(before, after);
    expect(
      parts
        .filter((p) => p.kind !== "added")
        .map((p) => p.text)
        .join(""),
    ).toBe(before);
    expect(
      parts
        .filter((p) => p.kind !== "removed")
        .map((p) => p.text)
        .join(""),
    ).toBe(after);
  });

  it("falls back to whole-text removal and addition for huge input", () => {
    const big = Array.from({ length: 700 }, (_, i) => `w${i}`).join(" ");
    const parts = wordDiff(big, `${big} extra`);
    expect(parts).toEqual([
      { kind: "removed", text: big },
      { kind: "added", text: `${big} extra` },
    ]);
  });
});
