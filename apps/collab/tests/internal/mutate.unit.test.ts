/* eslint-disable @typescript-eslint/no-base-to-string -- XmlFragment has its own toString */
import { randomUUID } from "node:crypto";
import * as Y from "yjs";
import { describe, expect, it } from "vitest";
import { snapshotBlocks, type SnapshotBlock } from "../../src/internal/blocks.js";
import { runOperations, scratchCopy } from "../../src/internal/mutate.js";
import { applyRequestSchema, type DocOp } from "../../src/internal/schema.js";
import { DOCUMENT_FRAGMENT } from "../../src/projection/project.js";
import { docFrom, fixtureState } from "../projection/helpers.js";

const fixture = (name: string): Y.Doc => docFrom(fixtureState(name));
const byId = (blocks: SnapshotBlock[], id: string): SnapshotBlock => {
  const found = blocks.find((b) => b.block_id === id);
  if (found === undefined) throw new Error(`block ${id} not found`);
  return found;
};
const xml = (doc: Y.Doc): string => doc.getXmlFragment(DOCUMENT_FRAGMENT).toString();

/** Dry run on a copy, then the same operations on the document, like the service does. */
function apply(doc: Y.Doc, ops: DocOp[]) {
  const scratch = scratchCopy(doc);
  const plan = runOperations(scratch, ops, true);
  if (plan.status === "ok") {
    const live = runOperations(doc, ops, false);
    expect(live.status).toBe("ok");
  }
  return plan;
}

describe("fingerprints", () => {
  it("are stable, Merkle over children, and ignore default props", () => {
    const doc = fixture("nested");
    const before = snapshotBlocks(doc);
    expect(snapshotBlocks(fixture("nested")).map((b) => b.fingerprint)).toEqual(
      before.map((b) => b.fingerprint),
    );
    const plan = apply(doc, [
      {
        op: "update_block",
        block_id: "a1x",
        expected_fingerprint: byId(before, "a1x").fingerprint,
        block: { text: "Level 2 changed" },
      },
    ]);
    expect(plan.status).toBe("ok");
    const after = snapshotBlocks(doc);
    expect(byId(after, "a1x").fingerprint).not.toBe(byId(before, "a1x").fingerprint);
    // Ancestors change, siblings and unrelated blocks do not.
    expect(byId(after, "a1").fingerprint).not.toBe(byId(before, "a1").fingerprint);
    expect(byId(after, "a").fingerprint).not.toBe(byId(before, "a").fingerprint);
    expect(byId(after, "a2").fingerprint).toBe(byId(before, "a2").fingerprint);
    expect(byId(after, "b").fingerprint).toBe(byId(before, "b").fingerprint);
  });

  it("reports types, props without defaults, depth, parents and rich", () => {
    const blocks = snapshotBlocks(fixture("inline"));
    expect(byId(blocks, "m1").rich).toBe(true);
    expect(byId(blocks, "m1").text).toContain("Plain bold italic");
    expect(byId(blocks, "br").rich).toBe(false);
    expect(byId(blocks, "br").text).toBe("line one\nline two");
    const nested = snapshotBlocks(fixture("nested"));
    expect(byId(nested, "a1x")).toMatchObject({ depth: 2, parent_block_id: "a1", props: {} });
    expect(byId(nested, "h").props).toEqual({ level: 2 });
    expect(snapshotBlocks(fixture("empty"))).toEqual([]);
  });
});

describe("runOperations", () => {
  const paragraph = (id: string, text: string, extra = {}) => ({
    id,
    type: "paragraph" as const,
    text,
    ...extra,
  });

  it("inserts blocks in BlockNote's layout (default attributes, nested groups, hard breaks)", () => {
    const doc = fixture("paragraphs");
    const [a, b, c] = [randomUUID(), randomUUID(), randomUUID()];
    const plan = apply(doc, [
      {
        op: "insert_blocks",
        position: { after_block_id: "p1" },
        blocks: [
          paragraph(a, "one\ntwo", {
            children: [{ id: b, type: "heading", props: { level: 2 }, text: "Child" }],
          }),
          { id: c, type: "checkListItem", props: { checked: true }, text: "done" },
        ],
      },
    ]);
    expect(plan.status).toBe("ok");
    const blocks = snapshotBlocks(doc);
    expect(blocks.map((x) => x.block_id).slice(0, 5)).toEqual(["p1", a, b, c, "p2"]);
    expect(byId(blocks, b)).toMatchObject({ depth: 1, parent_block_id: a, props: { level: 2 } });
    expect(byId(blocks, a).text).toBe("one\ntwo");
    const markup = xml(doc);
    expect(markup).toContain(
      `<blockcontainer id="${a}"><paragraph backgroundColor="default" textAlignment="left" textColor="default">one<hardbreak></hardbreak>two</paragraph>`,
    );
    expect(markup).toContain(`<checklistitem backgroundColor="default" checked="true"`);
    expect(markup).toContain(`<heading backgroundColor="default" isToggleable="false" level="2"`);
  });

  it("inserts into an empty document and into nothing at start/end", () => {
    const doc = fixture("empty");
    const id = randomUUID();
    expect(
      apply(doc, [
        { op: "insert_blocks", position: { at: "end" }, blocks: [paragraph(id, "first")] },
      ]).status,
    ).toBe("ok");
    expect(snapshotBlocks(doc).map((b) => b.block_id)).toEqual([id]);
    const start = randomUUID();
    apply(doc, [
      { op: "insert_blocks", position: { at: "start" }, blocks: [paragraph(start, "zero")] },
    ]);
    expect(snapshotBlocks(doc).map((b) => b.block_id)).toEqual([start, id]);
  });

  it("reports all conflicts and mutates nothing", () => {
    const doc = fixture("paragraphs");
    const before = xml(doc);
    const fp = byId(snapshotBlocks(doc), "p1").fingerprint;
    const plan = apply(doc, [
      { op: "delete_block", block_id: "nope", expected_fingerprint: fp },
      {
        op: "update_block",
        block_id: "p1",
        expected_fingerprint: "0".repeat(64),
        block: { text: "x" },
      },
      {
        op: "insert_blocks",
        position: { after_block_id: "ghost" },
        blocks: [paragraph(randomUUID(), "x")],
      },
      { op: "insert_blocks", position: { at: "end" }, blocks: [paragraph("p2", "dup")] },
      {
        op: "update_block",
        block_id: "p1",
        expected_fingerprint: fp,
        block: { props: { level: 2 }, text: "x" },
      },
    ]);
    expect(plan).toEqual({
      status: "conflict",
      conflicts: [
        { index: 0, block_id: "nope", reason: "missing" },
        { index: 1, block_id: "p1", reason: "changed" },
        { index: 2, block_id: "ghost", reason: "anchor_missing" },
        { index: 3, block_id: "p2", reason: "duplicate_id" },
        { index: 4, block_id: "p1", reason: "invalid" },
      ],
    });
    expect(xml(doc)).toBe(before);
  });

  it("evaluates operations in order: a stale second operation on the same block conflicts", () => {
    const doc = fixture("paragraphs");
    const fp = byId(snapshotBlocks(doc), "p1").fingerprint;
    const plan = apply(doc, [
      { op: "update_block", block_id: "p1", expected_fingerprint: fp, block: { text: "a" } },
      { op: "delete_block", block_id: "p1", expected_fingerprint: fp },
    ]);
    expect(plan).toEqual({
      status: "conflict",
      conflicts: [{ index: 1, block_id: "p1", reason: "changed" }],
    });
  });

  it("update_block keeps marks when only props change and drops them when the text changes", () => {
    const doc = fixture("inline");
    const fp = byId(snapshotBlocks(doc), "m1").fingerprint;
    const text = byId(snapshotBlocks(doc), "m1").text;
    apply(doc, [
      {
        op: "update_block",
        block_id: "m1",
        expected_fingerprint: fp,
        block: { type: "heading", props: { level: 3 }, text },
      },
    ]);
    const heading = byId(snapshotBlocks(doc), "m1");
    expect(heading).toMatchObject({ type: "heading", props: { level: 3 }, rich: true });
    expect(xml(doc)).toContain("<bold>bold</bold>");
    apply(doc, [
      {
        op: "update_block",
        block_id: "m1",
        expected_fingerprint: heading.fingerprint,
        block: { text: "plain now" },
      },
    ]);
    expect(byId(snapshotBlocks(doc), "m1")).toMatchObject({ text: "plain now", rich: false });
  });

  it("inverse operations restore the exact previous XML (marks, links, children, order)", () => {
    for (const name of ["inline", "nested", "lists", "code-quote", "headings"]) {
      const doc = fixture(name);
      const before = xml(doc);
      const blocks = snapshotBlocks(doc);
      const target = blocks.filter((b) => b.depth === 0).slice(0, 2);
      const ops: DocOp[] = [
        {
          op: "update_block",
          block_id: target[0]?.block_id ?? "",
          expected_fingerprint: target[0]?.fingerprint ?? "",
          block: { text: "changed text" },
        },
        {
          op: "delete_block",
          block_id: target[1]?.block_id ?? "",
          expected_fingerprint: target[1]?.fingerprint ?? "",
        },
        {
          op: "insert_blocks",
          position: { at: "end" },
          blocks: [paragraph(randomUUID(), "new")],
        },
      ];
      const plan = apply(doc, ops);
      expect([name, plan]).toEqual([name, expect.objectContaining({ status: "ok" })]);
      expect(xml(doc)).not.toBe(before);
      if (plan.status !== "ok") return;
      const undo = apply(doc, plan.inverse);
      expect(undo.status).toBe("ok");
      expect(xml(doc)).toBe(before);
    }
  });

  it("deleting the last child removes the empty group and the undo recreates it", () => {
    const doc = fixture("nested");
    const before = xml(doc);
    const blocks = snapshotBlocks(doc);
    const plan = apply(doc, [
      {
        op: "delete_block",
        block_id: "a1x",
        expected_fingerprint: byId(blocks, "a1x").fingerprint,
      },
      { op: "delete_block", block_id: "a2", expected_fingerprint: byId(blocks, "a2").fingerprint },
      {
        op: "delete_block",
        block_id: "a1",
        expected_fingerprint: byId(snapshotBlocks(doc), "a1").fingerprint,
      },
    ]);
    // a1's fingerprint changed after a1x was deleted, so the third operation conflicts.
    expect(plan.status).toBe("conflict");
    const ok = apply(doc, [
      {
        op: "delete_block",
        block_id: "a1x",
        expected_fingerprint: byId(blocks, "a1x").fingerprint,
      },
      { op: "delete_block", block_id: "a2", expected_fingerprint: byId(blocks, "a2").fingerprint },
    ]);
    expect(ok.status).toBe("ok");
    expect(xml(doc)).not.toContain('id="a1x"');
    expect(xml(doc)).toContain('<blockcontainer id="a1"><bulletlistitem');
    if (ok.status !== "ok") return;
    expect(apply(doc, ok.inverse).status).toBe("ok");
    expect(xml(doc)).toBe(before);
  });

  it("undo of an undo (redo) works and an undo conflicts after a later edit", () => {
    const doc = fixture("paragraphs");
    const original = xml(doc);
    const fp = byId(snapshotBlocks(doc), "p2").fingerprint;
    const first = apply(doc, [
      { op: "update_block", block_id: "p2", expected_fingerprint: fp, block: { text: "A" } },
    ]);
    if (first.status !== "ok") throw new Error("expected ok");
    const afterFirst = xml(doc);
    const undo = apply(doc, first.inverse);
    if (undo.status !== "ok") throw new Error("expected ok");
    expect(xml(doc)).toBe(original);
    expect(apply(doc, undo.inverse).status).toBe("ok");
    expect(xml(doc)).toBe(afterFirst);

    // A user edit after the change: the undo must not overwrite it.
    const text = doc.getXmlFragment(DOCUMENT_FRAGMENT).toArray()[0] as Y.XmlElement;
    const p2 = (text.toArray()[1] as Y.XmlElement).toArray()[0] as Y.XmlElement;
    (p2.toArray()[0] as Y.XmlText).insert(1, " user edit");
    expect(apply(doc, first.inverse)).toEqual({
      status: "conflict",
      conflicts: [{ index: 0, block_id: "p2", reason: "changed" }],
    });
  });

  it("rejects malformed restore payloads", () => {
    const doc = fixture("paragraphs");
    const plan = apply(doc, [
      {
        op: "restore",
        kind: "subtree",
        block_id: "zz",
        after_block_id: "p1",
        data: Buffer.from("garbage").toString("base64"),
      },
    ]);
    expect(plan).toEqual({
      status: "conflict",
      conflicts: [{ index: 0, block_id: "zz", reason: "invalid" }],
    });
  });
});

describe("request schema", () => {
  const base = {
    workspace_id: randomUUID(),
    page_id: randomUUID(),
    user_id: randomUUID(),
    changeset_id: "cs-1",
  };
  const insert = (blocks: unknown) => ({
    ...base,
    operations: [{ op: "insert_blocks", position: { at: "end" }, blocks }],
  });

  it("accepts the contract shapes and folds CRLF", () => {
    const parsed = applyRequestSchema.parse(
      insert([{ id: "b1", type: "paragraph", text: "a\r\nb", children: [] }]),
    );
    const op = parsed.operations[0];
    expect(op?.op === "insert_blocks" && op.blocks[0]?.text).toBe("a\nb");
  });

  it.each([
    ["unknown type", insert([{ id: "b1", type: "table", text: "" }])],
    ["text too long", insert([{ id: "b1", type: "paragraph", text: "x".repeat(20001) }])],
    ["nul in text", insert([{ id: "b1", type: "paragraph", text: "a\u0000b" }])],
    [
      "depth over 3",
      insert([
        {
          id: "a",
          type: "paragraph",
          text: "",
          children: [
            {
              id: "b",
              type: "paragraph",
              text: "",
              children: [
                {
                  id: "c",
                  type: "paragraph",
                  text: "",
                  children: [{ id: "d", type: "paragraph", text: "" }],
                },
              ],
            },
          ],
        },
      ]),
    ],
    ["extra key", { ...insert([{ id: "b1", type: "paragraph", text: "", x: 1 }]) }],
    ["empty blocks", insert([])],
    ["bad id", insert([{ id: "a b", type: "paragraph", text: "" }])],
    ["no operations", { ...base, operations: [] }],
  ])("rejects %s", (_name, body) => {
    expect(applyRequestSchema.safeParse(body).success).toBe(false);
  });

  it("accepts depth 3 (three nested levels below the top block)", () => {
    const body = insert([
      {
        id: "a",
        type: "paragraph",
        text: "",
        children: [
          {
            id: "b",
            type: "paragraph",
            text: "",
            children: [{ id: "c", type: "paragraph", text: "" }],
          },
        ],
      },
    ]);
    expect(applyRequestSchema.safeParse(body).success).toBe(true);
  });
});
