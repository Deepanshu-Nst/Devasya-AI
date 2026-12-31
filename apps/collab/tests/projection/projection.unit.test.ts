import * as Y from "yjs";
import { describe, expect, it } from "vitest";
import { projectDocument } from "../../src/projection/project.js";
import { uuidV5 } from "../../src/projection/uuid.js";
import { PAGE_ID } from "./helpers.js";

type Spec = {
  id?: string;
  type?: string;
  text?: string;
  attrs?: Record<string, string | number>;
  children?: Spec[];
};

/** Builds a document with the BlockNote layout by hand, for cases the editor cannot produce. */
function build(specs: Spec[]): Y.Doc {
  const doc = new Y.Doc();
  const fill = (group: Y.XmlElement, list: Spec[]): void => {
    for (const s of list) {
      const container = new Y.XmlElement("blockContainer");
      if (s.id !== undefined) container.setAttribute("id", s.id);
      const content = new Y.XmlElement(s.type ?? "paragraph");
      for (const [k, v] of Object.entries(s.attrs ?? {})) content.setAttribute(k, v as string);
      group.insert(group.length, [container]);
      container.insert(0, [content]);
      if (s.text !== undefined) content.insert(0, [new Y.XmlText(s.text)]);
      if (s.children !== undefined) {
        const inner = new Y.XmlElement("blockGroup");
        container.insert(1, [inner]);
        fill(inner, s.children);
      }
    }
  };
  const root = new Y.XmlElement("blockGroup");
  doc.getXmlFragment("document-store").insert(0, [root]);
  fill(root, specs);
  return doc;
}

const NS = "3d6f0a52-8c1e-4b7a-9f2d-6a1b0c9e7d44";

describe("uuidV5", () => {
  it("matches the RFC 4122 reference vector", () => {
    expect(uuidV5("www.example.com", "6ba7b810-9dad-11d1-80b4-00c04fd430c8")).toBe(
      "2ed6657d-e927-568b-95e1-2665a8aea6a2",
    );
  });
  it("derives block ids from page and source id", () => {
    const [block] = projectDocument(build([{ id: "abc", text: "x" }]), PAGE_ID);
    expect(block?.id).toBe(uuidV5(`${PAGE_ID}:abc`, NS));
    expect(block?.id).toMatch(
      /^[0-9a-f]{8}-[0-9a-f]{4}-5[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/,
    );
    expect(
      projectDocument(build([{ id: "abc" }]), "99999999-2222-4333-8444-555555555555")[0]?.id,
    ).not.toBe(block?.id);
  });
});

describe("projectDocument edge cases", () => {
  it("dedupes duplicate ids in document order", () => {
    const rows = projectDocument(
      build([
        { id: "a", text: "one" },
        { id: "a", text: "two", children: [{ id: "a", text: "three" }] },
        { id: "a~2", text: "real" },
        { id: "b" },
        { id: "b" },
      ]),
      PAGE_ID,
    );
    expect(rows.map((r) => r.sourceBlockId)).toEqual(["a", "a~3", "a~4", "a~2", "b", "b~2"]);
    expect(new Set(rows.map((r) => r.id)).size).toBe(rows.length);
    expect(rows[2]?.parentSourceBlockId).toBe("a~3");
  });

  it("gives deterministic ids to blocks without an id and shortens oversized ids", () => {
    const long = "x".repeat(500);
    const rows = projectDocument(
      build([{ text: "a" }, { id: long, text: "b" }, { text: "c" }]),
      PAGE_ID,
    );
    expect(rows.map((r) => r.sourceBlockId.length)).toEqual([9, 66, 9]);
    expect(rows.every((r) => r.sourceBlockId.length <= 128)).toBe(true);
    expect(
      projectDocument(build([{ text: "a" }, { id: long, text: "b" }, { text: "c" }]), PAGE_ID),
    ).toEqual(rows);
  });

  it("projects unknown block types generically", () => {
    const rows = projectDocument(
      build([
        { id: "w", type: "weirdWidget", text: "  inside   widget ", attrs: { flavour: "x" } },
        { id: "bad", type: "9 not-a-name", text: "t" },
      ]),
      PAGE_ID,
    );
    expect(rows[0]).toMatchObject({ blockType: "weirdWidget", text: "inside widget" });
    expect(rows[0]?.properties.props).toEqual({ flavour: "x" });
    expect(rows[1]?.blockType).toBe("unknown");
  });

  it("does not drop foreign nodes at the root", () => {
    const doc = new Y.Doc();
    const fragment = doc.getXmlFragment("document-store");
    fragment.insert(0, [new Y.XmlText("loose text"), new Y.XmlElement("mystery")]);
    const rows = projectDocument(doc, PAGE_ID);
    expect(rows.map((r) => [r.blockType, r.text])).toEqual([
      ["text", "loose text"],
      ["mystery", ""],
    ]);
  });

  it("projects an untouched document to nothing", () => {
    expect(projectDocument(new Y.Doc(), PAGE_ID)).toEqual([]);
  });

  it("removes NUL and lone surrogates and caps the text length", () => {
    const [row] = projectDocument(
      build([{ id: "n", text: `a\u0000b\ud800c${"y".repeat(30000)}` }]),
      PAGE_ID,
    );
    expect(row?.text.startsWith("a b\ufffdc") || row?.text.startsWith("ab\ufffdc")).toBe(true);
    expect(Array.from(row?.text ?? "").length).toBe(20000);
    expect(row?.text).not.toContain("\u0000");
  });

  it("caps heading paths at 16 entries of 200 characters and depth at 64", () => {
    const headings: Spec[] = Array.from({ length: 20 }, (_, i) => ({
      id: `h${String(i)}`,
      type: "heading",
      text: `${"H".repeat(300)}${String(i)}`,
      attrs: { level: i + 1 },
    }));
    const rows = projectDocument(build([...headings, { id: "p", text: "body" }]), PAGE_ID);
    const body = rows[rows.length - 1];
    expect(body?.headingPath).toHaveLength(16);
    expect(body?.headingPath.every((h) => h.length <= 200)).toBe(true);
    expect((body?.headingContext.length ?? 0) <= 4000).toBe(true);

    let deep: Spec = { id: "leaf", text: "x" };
    for (let i = 0; i < 70; i++) deep = { id: `d${String(i)}`, children: [deep] };
    const all = projectDocument(build([deep]), PAGE_ID);
    expect(Math.max(...all.map((r) => r.depth))).toBe(64);
  });

  it("hash changes with text, type, parent and position but not with ordinal-only shifts", () => {
    const hash = (specs: Spec[], id: string): string =>
      projectDocument(build(specs), PAGE_ID)
        .find((r) => r.sourceBlockId === id)
        ?.contentHash.toString("hex") ?? "";
    const base = hash(
      [
        { id: "a", text: "x" },
        { id: "b", text: "y" },
      ],
      "b",
    );
    expect(
      hash(
        [
          { id: "a", text: "x" },
          { id: "b", text: "z" },
        ],
        "b",
      ),
    ).not.toBe(base);
    expect(
      hash(
        [
          { id: "a", text: "x" },
          { id: "b", type: "quote", text: "y" },
        ],
        "b",
      ),
    ).not.toBe(base);
    expect(hash([{ id: "a", text: "x", children: [{ id: "b", text: "y" }] }], "b")).not.toBe(base);
    expect(hash([{ id: "b", text: "y" }], "b")).not.toBe(base); // position changed
    expect(
      hash(
        [
          { id: "a", text: "changed" },
          { id: "b", text: "y" },
        ],
        "b",
      ),
    ).toBe(base);
  });

  it("projects a heading's nested children inside its section", () => {
    const rows = projectDocument(
      build([
        {
          id: "h",
          type: "heading",
          text: "Top",
          attrs: { level: 1 },
          children: [{ id: "c", text: "child" }],
        },
        { id: "after", text: "after" },
      ]),
      PAGE_ID,
    );
    expect(rows.map((r) => r.headingContext)).toEqual(["", "Top", "Top"]);
  });
});
