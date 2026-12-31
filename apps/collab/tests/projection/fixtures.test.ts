import * as Y from "yjs";
import { describe, expect, it } from "vitest";
import {
  PAGE_ID,
  asRow,
  docFrom,
  fixtureBlocks,
  fixtureNames,
  fixtureState,
  flatten,
  project,
  type EditorBlock,
} from "./helpers.js";
import { projectDocument } from "../../src/projection/project.js";

const NOISE: Record<string, unknown> = {
  backgroundColor: "default",
  textColor: "default",
  textAlignment: "left",
  isToggleable: false,
  name: "",
  caption: "",
  colspan: 1,
  rowspan: 1,
  checked: false,
};

describe("real BlockNote fixtures", () => {
  it("has fixtures for the expected scenarios", () => {
    expect(fixtureNames()).toEqual(
      expect.arrayContaining([
        "empty",
        "paragraphs",
        "headings",
        "lists",
        "nested",
        "code-quote",
        "table",
        "inline",
        "media",
        "edited-v1",
        "edited-v2",
      ]),
    );
  });

  describe.each(fixtureNames().filter((n) => n !== "empty"))("%s", (name) => {
    const blocks = project(fixtureState(name));
    const editorBlocks = fixtureBlocks(name);

    it("matches BlockNote's own reading (ids, types, nesting, order, text)", () => {
      expect(blocks.map(asRow)).toEqual(flatten(editorBlocks));
      expect(blocks.length).toBeGreaterThan(0);
    });

    it("keeps meaningful props and drops default-only ones", () => {
      const byId = new Map<string, EditorBlock>();
      const index = (list: EditorBlock[]): void => {
        for (const b of list) {
          byId.set(b.id, b);
          index(b.children);
        }
      };
      index(editorBlocks);
      for (const b of blocks) {
        const expected = Object.fromEntries(
          Object.entries(byId.get(b.sourceBlockId)?.props ?? {}).filter(
            ([k, v]) => !(k in NOISE && NOISE[k] === v),
          ),
        );
        expect(b.properties.props).toEqual(expected);
      }
    });

    it("is deterministic, also after re-encoding", () => {
      const state = fixtureState(name);
      const first = project(state);
      expect(project(state)).toEqual(first);
      const doc = docFrom(state);
      expect(projectDocument(docFrom(Y.encodeStateAsUpdate(doc)), PAGE_ID)).toEqual(first);
      const v2 = new Y.Doc();
      Y.applyUpdateV2(v2, Y.encodeStateAsUpdateV2(doc));
      expect(projectDocument(v2, PAGE_ID)).toEqual(first);
    });
  });

  it("projects the empty document to no rows", () => {
    expect(project(fixtureState("empty"))).toEqual([]);
    // BlockNote shows a virtual empty paragraph that is not stored in Yjs.
    expect(fixtureBlocks("empty")).toHaveLength(1);
  });

  it("projects headings with section paths", () => {
    const rows = project(fixtureState("headings")).map((b) => [b.sourceBlockId, b.headingContext]);
    expect(rows).toEqual([
      ["intro", ""],
      ["h1a", ""],
      ["h1a-p", "Handbook"],
      ["h2a", "Handbook"],
      ["h3a", "Handbook / Onboarding"],
      ["h3a-p", "Handbook / Onboarding / Laptop"],
      ["h2b", "Handbook"],
      ["h2b-p", "Handbook / Benefits"],
      ["h1b", ""],
      ["h1b-p", "Appendix"],
    ]);
    const h3 = project(fixtureState("headings")).find((b) => b.sourceBlockId === "h3a-p");
    expect(h3?.headingPath).toEqual(["Handbook", "Onboarding", "Laptop"]);
  });

  it("scopes nested headings to their subtree", () => {
    const byId = Object.fromEntries(
      project(fixtureState("nested")).map((b) => [b.sourceBlockId, b.headingContext]),
    );
    expect(byId["a"]).toBe("Plan");
    expect(byId["a1x"]).toBe("Plan");
    expect(byId["bp"]).toBe("Plan / Nested heading");
    expect(byId["c"]).toBe("Plan");
  });

  it("projects tables with ' | ' between cells and newlines between rows", () => {
    const table = project(fixtureState("table")).find((b) => b.blockType === "table");
    expect(table?.text).toBe("Plan | Price\nFree | 0\nTeam | 12 / seat");
    expect(table?.headingContext).toBe("Prices");
  });

  it("extracts links, marks and NFKC text", () => {
    const rows = Object.fromEntries(
      project(fixtureState("inline")).map((b) => [b.sourceBlockId, b]),
    );
    expect(rows["m1"]?.properties.marks).toEqual([
      "bold",
      "code",
      "italic",
      "strike",
      "textColor",
      "underline",
    ]);
    expect(rows["l1"]?.properties.links).toEqual([
      { href: "https://example.com/docs", text: "the docs" },
      { href: "https://example.org", text: "another link" },
    ]);
    expect(rows["l1"]?.text).toBe("See the docs and another link.");
    expect(rows["u1"]?.text).toBe("fine ABC 1 café nbsp tabs");
    expect(rows["br"]?.text).toBe("line one line two");
  });

  it("keeps type-specific props", () => {
    const rows = Object.fromEntries(
      project(fixtureState("lists")).map((b) => [b.sourceBlockId, b]),
    );
    expect(rows["cl1"]?.properties.props).toEqual({ checked: true });
    expect(rows["cl2"]?.properties.props).toEqual({});
    const code = project(fixtureState("code-quote")).find((b) => b.blockType === "codeBlock");
    expect(code?.properties.props).toEqual({ language: "typescript" });
    expect(code?.text).toBe("const answer = 42; console.log(answer);");
  });

  describe("edited document", () => {
    const v1 = project(fixtureState("edited-v1"));
    const v2 = project(fixtureState("edited-v2"));
    const ids = (rows: typeof v1): Record<string, (typeof v1)[number]> =>
      Object.fromEntries(rows.map((b) => [b.sourceBlockId, b]));

    it("keeps ids stable across edits", () => {
      const a = ids(v1);
      const b = ids(v2);
      for (const id of ["e-h", "e1", "e3", "e4"]) expect(b[id]?.id).toBe(a[id]?.id);
    });

    it("reflects the change, deletion, insertion, move and re-nesting", () => {
      const a = ids(v1);
      const b = ids(v2);
      expect(b["e1"]?.text).toBe("Alpha (changed)");
      expect(b["e1"]?.contentHash.equals(a["e1"]?.contentHash ?? Buffer.alloc(0))).toBe(false);
      expect(b["e2"]).toBeUndefined();
      expect(b["e5"]?.text).toBe("Epsilon (new)");
      expect(b["e6"]?.parentSourceBlockId).toBe("e3");
      expect(b["e4"]?.ordinal).toBeLessThan(b["e5"]?.ordinal ?? 0);
      expect(a["e4"]?.ordinal).toBeGreaterThan(a["e3"]?.ordinal ?? 0);
      // Unchanged block: same hash.
      expect(b["e-h"]?.contentHash.equals(a["e-h"]?.contentHash ?? Buffer.alloc(0))).toBe(true);
    });

    it("gives the same result for incremental and full state", () => {
      const doc = docFrom(fixtureState("edited-v1"));
      const full = fixtureState("edited-v2");
      Y.applyUpdate(doc, full);
      expect(projectDocument(doc, PAGE_ID)).toEqual(v2);
    });
  });
});
