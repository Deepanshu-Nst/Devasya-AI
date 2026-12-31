import { describe, expect, it } from "vitest";

import { parseInline, parseMarkdown, safeHref } from "./markdown";

describe("safeHref", () => {
  it("allows only http and https", () => {
    expect(safeHref("https://example.test/a")).toBe("https://example.test/a");
    expect(safeHref("http://example.test/")).toBe("http://example.test/");
    expect(safeHref("javascript:alert(1)")).toBeNull();
    expect(safeHref("data:text/html,x")).toBeNull();
    expect(safeHref("/relative")).toBeNull();
  });
});

describe("parseInline", () => {
  it("parses emphasis, code, links and citations", () => {
    expect(parseInline("a **b** *c* `d` [S1] [S2, S3]")).toEqual([
      { type: "text", text: "a " },
      { type: "strong", children: [{ type: "text", text: "b" }] },
      { type: "text", text: " " },
      { type: "em", children: [{ type: "text", text: "c" }] },
      { type: "text", text: " " },
      { type: "code", text: "d" },
      { type: "text", text: " " },
      { type: "cite", refs: ["S1"] },
      { type: "text", text: " " },
      { type: "cite", refs: ["S2", "S3"] },
    ]);
  });

  it("drops unsafe link targets and keeps the label as text", () => {
    expect(parseInline("[x](javascript:alert(1))").every((n) => n.type === "text")).toBe(true);
    expect(parseInline("[x](https://e.test)")[0]).toMatchObject({ type: "link" });
  });

  it("keeps raw HTML literal", () => {
    expect(parseInline("<img src=x onerror=alert(1)>")).toEqual([
      { type: "text", text: "<img src=x onerror=alert(1)>" },
    ]);
  });

  it("does not treat snake_case as emphasis", () => {
    expect(parseInline("a_b_c")).toEqual([{ type: "text", text: "a_b_c" }]);
  });
});

describe("parseMarkdown", () => {
  it("parses headings, paragraphs, nested lists and code fences", () => {
    const blocks = parseMarkdown(
      [
        "## Title",
        "",
        "Line one",
        "line two",
        "",
        "- a",
        "  - b",
        "- c",
        "",
        "```ts",
        "x < 1",
        "```",
      ].join("\n"),
    );
    expect(blocks.map((b) => b.type)).toEqual(["heading", "paragraph", "list", "code"]);
    const list = blocks[2]!;
    if (list.type !== "list") throw new Error("expected list");
    expect(list.items).toHaveLength(2);
    expect(list.items[0]!.children[0]!.items).toHaveLength(1);
    expect(blocks[3]).toEqual({ type: "code", lang: "ts", text: "x < 1" });
    expect(blocks[1]).toMatchObject({ inline: [{ type: "text", text: "Line one line two" }] });
  });

  it("tolerates an unterminated code fence while streaming", () => {
    expect(parseMarkdown("```\nabc")).toEqual([{ type: "code", lang: "", text: "abc" }]);
  });

  it("parses numbered lists and quotes", () => {
    const blocks = parseMarkdown("1. one\n2. two\n\n> quoted");
    expect(blocks[0]).toMatchObject({ type: "list", ordered: true });
    expect(blocks[1]).toMatchObject({ type: "quote" });
  });

  // Shape taken from a live Groq answer (live-10q Q3): GFM table with <br> inside cells.
  it("parses GFM tables, <br> in cells and horizontal rules", () => {
    const blocks = parseMarkdown(
      [
        "| Step | What to Do | Why |",
        "|------|:-----------|-----|",
        "| **1. Agenda** | • Two bullets<br>• Share early | Everyone *prepares* [S1] |",
        "| 2. Time-box | Use a timer | a \\| b |",
        "",
        "---",
        "After",
      ].join("\n"),
    );
    expect(blocks.map((b) => b.type)).toEqual(["table", "rule", "paragraph"]);
    const table = blocks[0]!;
    if (table.type !== "table") throw new Error("expected table");
    expect(table.header).toHaveLength(3);
    expect(table.rows).toHaveLength(2);
    expect(table.rows[0]![0]).toEqual([
      { type: "strong", children: [{ type: "text", text: "1. Agenda" }] },
    ]);
    expect(table.rows[0]![1]).toEqual([
      { type: "text", text: "• Two bullets" },
      { type: "break" },
      { type: "text", text: "• Share early" },
    ]);
    expect(table.rows[0]![2]).toContainEqual({ type: "cite", refs: ["S1"] });
    expect(table.rows[1]![2]).toEqual([{ type: "text", text: "a | b" }]);
  });

  it("keeps raw HTML other than a cell <br> literal, and needs a delimiter row for a table", () => {
    expect(parseMarkdown("a | b\nnot a delimiter")[0]).toMatchObject({ type: "paragraph" });
    const table = parseMarkdown("| x |\n|---|\n| <b>hi</b> |")[0]!;
    if (table.type !== "table") throw new Error("expected table");
    expect(table.rows[0]![0]).toEqual([{ type: "text", text: "<b>hi</b>" }]);
    expect(parseMarkdown("text <br> stays")[0]).toMatchObject({
      inline: [{ type: "text", text: "text <br> stays" }],
    });
  });
});
