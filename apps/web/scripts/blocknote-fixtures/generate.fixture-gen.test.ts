/**
 * Generates the BlockNote/Yjs fixtures used by apps/collab's projection tests, with the
 * exact editor version installed in apps/web. It is NOT part of `pnpm test`; run it with
 *
 *   pnpm --filter @devasya/web fixtures:generate      (or the command in the README)
 *
 * Every fixture is written as `<name>.ydoc.bin` (Y.encodeStateAsUpdate of the collaborative
 * document, fragment `document-store`) and `<name>.blocks.json` (BlockNote's own reading of
 * that state, `editor.document`). The editor runs mounted in jsdom with the same
 * `withCollaboration` setup as src/features/editor/editor-surface.tsx, so the Yjs structure
 * is what a real browser produces.
 */
import { BlockNoteEditor, type PartialBlock } from "@blocknote/core";
import { withCollaboration } from "@blocknote/core/yjs";
import { mkdirSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import * as Y from "yjs";
import { describe, expect, it } from "vitest";

const FRAGMENT = "document-store";
const OUT = resolve(
  dirname(fileURLToPath(import.meta.url)),
  "../../../collab/tests/fixtures/blocknote",
);

type Blocks = PartialBlock[];

interface Session {
  doc: Y.Doc;
  editor: BlockNoteEditor;
}

function open(initial?: Blocks): Session {
  const doc = new Y.Doc();
  const editor = BlockNoteEditor.create(
    withCollaboration({
      collaboration: {
        fragment: doc.getXmlFragment(FRAGMENT),
        user: { name: "fixture", color: "#888888" },
      },
    }),
  ) as unknown as BlockNoteEditor;
  const element = document.createElement("div");
  document.body.appendChild(element);
  editor.mount(element);
  if (initial !== undefined) editor.replaceBlocks(editor.document, initial);
  return { doc, editor };
}

function save(name: string, session: Session): void {
  mkdirSync(OUT, { recursive: true });
  writeFileSync(resolve(OUT, `${name}.ydoc.bin`), Y.encodeStateAsUpdate(session.doc));
  writeFileSync(
    resolve(OUT, `${name}.blocks.json`),
    `${JSON.stringify(session.editor.document, null, 2)}\n`,
  );
}

const t = (text: string, styles: Record<string, boolean | string> = {}) => ({
  type: "text" as const,
  text,
  styles,
});

const scenarios: Record<string, () => Blocks> = {
  paragraphs: () => [
    { id: "p1", type: "paragraph", content: "First paragraph." },
    { id: "p2", type: "paragraph", content: "Second   paragraph with   extra spaces." },
    { id: "p3", type: "paragraph", content: [] },
    { id: "p4", type: "paragraph", content: "Last one." },
  ],
  headings: () => [
    { id: "intro", type: "paragraph", content: "Before any heading." },
    { id: "h1a", type: "heading", props: { level: 1 }, content: "Handbook" },
    { id: "h1a-p", type: "paragraph", content: "Welcome." },
    { id: "h2a", type: "heading", props: { level: 2 }, content: "Onboarding" },
    { id: "h3a", type: "heading", props: { level: 3 }, content: "Laptop" },
    { id: "h3a-p", type: "paragraph", content: "Pick up your laptop." },
    { id: "h2b", type: "heading", props: { level: 2 }, content: "Benefits" },
    { id: "h2b-p", type: "paragraph", content: "Health and pension." },
    { id: "h1b", type: "heading", props: { level: 1 }, content: "Appendix" },
    { id: "h1b-p", type: "paragraph", content: "Forms." },
  ],
  lists: () => [
    { id: "bl1", type: "bulletListItem", content: "Bullet one" },
    { id: "bl2", type: "bulletListItem", content: "Bullet two" },
    { id: "nl1", type: "numberedListItem", content: "Step one" },
    { id: "nl2", type: "numberedListItem", content: "Step two" },
    { id: "cl1", type: "checkListItem", props: { checked: true }, content: "Done task" },
    { id: "cl2", type: "checkListItem", props: { checked: false }, content: "Open task" },
    { id: "tg1", type: "toggleListItem", content: "Toggle item" },
  ],
  nested: () => [
    { id: "h", type: "heading", props: { level: 2 }, content: "Plan" },
    {
      id: "a",
      type: "bulletListItem",
      content: "Level 0",
      children: [
        {
          id: "a1",
          type: "bulletListItem",
          content: "Level 1 first",
          children: [{ id: "a1x", type: "paragraph", content: "Level 2 deep" }],
        },
        { id: "a2", type: "numberedListItem", content: "Level 1 second" },
      ],
    },
    {
      id: "b",
      type: "paragraph",
      content: "Sibling",
      children: [
        { id: "bh", type: "heading", props: { level: 3 }, content: "Nested heading" },
        { id: "bp", type: "paragraph", content: "Under nested heading" },
      ],
    },
    { id: "c", type: "paragraph", content: "After nested" },
  ],
  "code-quote": () => [
    { id: "q1", type: "quote", content: "To be or not to be." },
    {
      id: "code1",
      type: "codeBlock",
      props: { language: "typescript" },
      content: "const answer = 42;\nconsole.log(answer);",
    },
  ],
  table: () => [
    { id: "th", type: "heading", props: { level: 2 }, content: "Prices" },
    {
      id: "tbl",
      type: "table",
      content: {
        type: "tableContent",
        rows: [
          { cells: ["Plan", "Price"] },
          { cells: ["Free", "0"] },
          { cells: [[t("Team", { bold: true })], "12 / seat"] },
        ],
      },
    },
    { id: "tp", type: "paragraph", content: "Prices exclude tax." },
  ],
  inline: () => [
    {
      id: "m1",
      type: "paragraph",
      content: [
        t("Plain "),
        t("bold", { bold: true }),
        t(" "),
        t("italic", { italic: true }),
        t(" "),
        t("both", { bold: true, italic: true }),
        t(" "),
        t("under", { underline: true }),
        t(" "),
        t("strike", { strike: true }),
        t(" "),
        t("code", { code: true }),
        t(" "),
        t("red", { textColor: "red" }),
      ],
    },
    {
      id: "l1",
      type: "paragraph",
      content: [
        t("See "),
        {
          type: "link",
          href: "https://example.com/docs",
          content: [t("the docs", { bold: true })],
        },
        t(" and "),
        { type: "link", href: "https://example.org", content: "another link" },
        t("."),
      ],
    },
    { id: "u1", type: "paragraph", content: "ﬁne ＡＢＣ ① café\u00a0nbsp  \t tabs" },
    { id: "u2", type: "paragraph", content: "emoji 🙂 and 日本語" },
    { id: "br", type: "paragraph", content: "line one\nline two" },
  ],
  media: () => [
    { id: "div", type: "divider" },
    {
      id: "img",
      type: "image",
      props: { url: "https://example.com/a.png", caption: "A caption", name: "a.png" },
    },
    { id: "vid", type: "video", props: { url: "https://example.com/v.mp4", caption: "Clip" } },
    { id: "aud", type: "audio", props: { url: "https://example.com/a.mp3" } },
    { id: "fil", type: "file", props: { url: "https://example.com/f.pdf", name: "f.pdf" } },
  ],
};

describe("blocknote fixture generator", () => {
  it("covers every block type of the default schema", () => {
    const { editor } = open([]);
    const covered = new Set<string>();
    for (const make of Object.values(scenarios)) {
      const walk = (blocks: Blocks): void => {
        for (const b of blocks) {
          if (b.type !== undefined) covered.add(b.type);
          walk((b.children ?? []) as Blocks);
        }
      };
      walk(make());
    }
    expect([...covered].sort()).toEqual(Object.keys(editor.schema.blockSpecs).sort());
  });

  it("writes the fixtures", () => {
    // The empty document: a mounted editor that nobody typed into.
    save("empty", open());
    for (const [name, make] of Object.entries(scenarios)) save(name, open(make()));

    // A document edited in place: a changed block, a moved block, a deleted block, an
    // inserted block and a re-nested block. `edited-v1` and `edited-v2` are the same
    // collaborative document before and after the edits (same Y.Doc lineage).
    const edited = open([
      { id: "e-h", type: "heading", props: { level: 2 }, content: "Roadmap" },
      { id: "e1", type: "paragraph", content: "Alpha" },
      { id: "e2", type: "paragraph", content: "Beta" },
      { id: "e3", type: "bulletListItem", content: "Gamma" },
      { id: "e4", type: "paragraph", content: "Delta" },
    ]);
    save("edited-v1", edited);
    const { editor } = edited;
    editor.updateBlock("e1", { content: "Alpha (changed)" });
    editor.removeBlocks(["e2"]);
    editor.insertBlocks([{ id: "e5", type: "paragraph", content: "Epsilon (new)" }], "e3", "after");
    editor.setTextCursorPosition("e4");
    editor.moveBlocksUp();
    editor.updateBlock("e3", { children: [{ id: "e6", type: "paragraph", content: "Child" }] });
    save("edited-v2", edited);
  });
});
