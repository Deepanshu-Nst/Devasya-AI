/* eslint-disable @typescript-eslint/no-unsafe-assignment, @typescript-eslint/no-unsafe-member-access, @typescript-eslint/no-unsafe-argument, @typescript-eslint/no-unsafe-return, @typescript-eslint/no-unsafe-call, @typescript-eslint/no-base-to-string -- responses are untyped JSON; XmlFragment has its own toString */
import { randomUUID } from "node:crypto";
import * as Y from "yjs";
import { afterAll, afterEach, beforeAll, describe, expect, it } from "vitest";
import { PostgresDocumentStore } from "../../src/persistence.js";
import { DOCUMENT_FRAGMENT } from "../../src/projection/project.js";
import { CHANGESETS_MAP } from "../../src/internal/mutate.js";
import { MAX_BODY_BYTES } from "../../src/internal/schema.js";
import { Inspector } from "../projection/pg.js";
import { docFrom, fixtureState } from "../projection/helpers.js";
import { Seeder, type SeededWorkspace } from "../support/db.js";
import {
  connect,
  docName,
  startHarness,
  testConfig,
  waitFor,
  type ConnectResult,
  type Harness,
} from "../support/harness.js";
import { createTestKeys, signToken, type TestKeys } from "../support/jwt.js";
import { SECRET, baseUrl, call, type CallOptions, type CallResult } from "./support.js";

type Json = Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any

const para = (id: string, text: string, extra: Record<string, unknown> = {}): Json => ({
  id,
  type: "paragraph",
  text,
  ...extra,
});

describe("internal document service (Postgres)", () => {
  const seed = new Seeder();
  let keys: TestKeys;
  let h: Harness;
  let ws: SeededWorkspace;
  let inspect: Inspector;
  let owner: string;
  let editor: string;
  let viewer: string;
  let outsider: string;
  let otherWs: SeededWorkspace;
  const opened: ConnectResult[] = [];

  const newPage = async (initial?: string): Promise<{ page: string; name: string }> => {
    const page = await seed.createPage(ws);
    const name = docName(ws.workspaceId, page);
    if (initial !== undefined) {
      await new PostgresDocumentStore(seed.collab).store(name, fixtureState(initial));
    }
    return { page, name };
  };

  const snapshot = (page: string, o: Partial<CallOptions> = {}): Promise<CallResult> =>
    call(h, "snapshot", { sub: owner, ws: ws.workspaceId, page, ...o });
  const apply = (
    page: string,
    changesetId: string,
    operations: unknown[],
    o: Partial<CallOptions> = {},
  ): Promise<CallResult> =>
    call(h, "apply", {
      sub: editor,
      ws: ws.workspaceId,
      page,
      body: { changeset_id: changesetId, source_revision: 0, operations },
      ...o,
    });
  const blocksOf = (r: CallResult): Json[] => r.json["blocks"] as Json[];
  const block = (r: CallResult, id: string): Json => {
    const found = blocksOf(r).find((b) => b["block_id"] === id);
    if (found === undefined) throw new Error(`block ${id} missing from snapshot`);
    return found;
  };
  const stored = async (page: string): Promise<{ doc: Y.Doc; version: number; xml: string }> => {
    const { state, version } = await seed.readDocument(page);
    const doc = new Y.Doc();
    if (state !== null) Y.applyUpdate(doc, state);
    return { doc, version, xml: doc.getXmlFragment(DOCUMENT_FRAGMENT).toString() };
  };
  const open = async (name: string, user: string): Promise<ConnectResult> => {
    const r = await connect(h.url, name, await signToken(keys, { sub: user }));
    opened.push(r);
    return r;
  };

  beforeAll(async () => {
    keys = await createTestKeys();
    h = await startHarness({
      keys,
      config: testConfig({ COLLAB_INTERNAL_SECRET: SECRET }),
    });
    ws = await seed.createWorkspace();
    otherWs = await seed.createWorkspace();
    owner = ws.ownerId;
    editor = await seed.addMember(ws, "editor");
    viewer = await seed.addMember(ws, "viewer");
    outsider = otherWs.ownerId;
    inspect = new Inspector(seed, ws);
  });

  afterEach(() => {
    for (const r of opened.splice(0)) r.provider.destroy();
  });

  afterAll(async () => {
    await inspect.close();
    await h.stop();
    await seed.close();
  });

  describe("disabled without COLLAB_INTERNAL_SECRET", () => {
    it("answers 404 and leaves /health alone", async () => {
      const plain = await startHarness({ keys });
      try {
        const page = await seed.createPage(ws);
        const r = await call(plain, "snapshot", { sub: owner, ws: ws.workspaceId, page });
        expect(r.status).toBe(404);
        expect(r.json).toEqual({ error: "not_found" });
        const health = await fetch(`${baseUrl(plain)}/health`);
        expect(health.status).toBe(200);
      } finally {
        await plain.stop();
      }
    });
  });

  describe("request authentication", () => {
    let page: string;
    beforeAll(async () => {
      page = (await newPage("paragraphs")).page;
    });
    const base = (): CallOptions => ({ sub: owner, ws: ws.workspaceId, page });
    const expectError = (r: CallResult, status: number, code: string): void => {
      expect(r.status).toBe(status);
      expect(r.json["error"]).toEqual({ code, message: expect.any(String) });
    };

    it("accepts a valid request", async () => {
      const r = await call(h, "snapshot", base());
      expect(r.status).toBe(200);
      expect(blocksOf(r).map((b) => b["block_id"])).toEqual(["p1", "p2", "p3", "p4"]);
    });

    it("rejects a bad signature", async () => {
      expectError(
        await call(h, "snapshot", { ...base(), secret: `other-${"y".repeat(40)}` }),
        401,
        "unauthorized",
      );
    });

    it("rejects a missing or malformed Authorization header", async () => {
      expectError(
        await call(h, "snapshot", { ...base(), authorization: null }),
        401,
        "unauthorized",
      );
      expectError(
        await call(h, "snapshot", { ...base(), authorization: "Basic abc" }),
        401,
        "unauthorized",
      );
    });

    it("rejects a body whose hash differs from the signed hash", async () => {
      const tampered = JSON.stringify({
        workspace_id: ws.workspaceId,
        page_id: page,
        user_id: owner,
        extra: 1,
      });
      const r = await call(h, "snapshot", {
        ...base(),
        rawBody: tampered,
        bodyHash: "0".repeat(64),
      });
      expectError(r, 401, "unauthorized");
    });

    it("rejects a replayed jti", async () => {
      const jti = randomUUID();
      expect((await call(h, "snapshot", { ...base(), jti })).status).toBe(200);
      expectError(await call(h, "snapshot", { ...base(), jti }), 401, "unauthorized");
    });

    it.each([
      ["expired token", { iat: -300, lifetime: 30 }],
      ["lifetime above 60 s", { lifetime: 120 }],
      ["wrong issuer", { issuer: "someone-else" }],
      ["wrong audience", { audience: "devasya-api" }],
      ["wrong op claim", { op: "apply" as const }],
    ])("rejects %s", async (_name, o) => {
      expectError(await call(h, "snapshot", { ...base(), ...o }), 401, "unauthorized");
    });

    it("rejects claims that differ from the body", async () => {
      const other = randomUUID();
      expectError(
        await call(h, "snapshot", { ...base(), body: { page_id: other } }),
        401,
        "unauthorized",
      );
      expectError(
        await call(h, "snapshot", { ...base(), body: { user_id: editor } }),
        401,
        "unauthorized",
      );
      expectError(
        await call(h, "snapshot", { ...base(), body: { workspace_id: otherWs.workspaceId } }),
        401,
        "unauthorized",
      );
    });

    it("rejects non-JSON content, invalid JSON and unknown fields with 400", async () => {
      expectError(
        await call(h, "snapshot", { ...base(), contentType: "text/plain" }),
        400,
        "invalid_request",
      );
      expectError(
        await call(h, "snapshot", { ...base(), rawBody: "{nope" }),
        400,
        "invalid_request",
      );
      expectError(await call(h, "snapshot", { ...base(), body: { x: 1 } }), 400, "invalid_request");
      expectError(await apply(page, "c", [{ op: "explode" }]), 400, "invalid_request");
    });

    it("rejects bodies over 1 MiB with 413", async () => {
      const r = await call(h, "apply", {
        ...base(),
        rawBody: JSON.stringify({ pad: "x".repeat(MAX_BODY_BYTES) }),
      });
      expectError(r, 413, "payload_too_large");
    });

    it("answers 404 for unknown internal routes and other methods", async () => {
      const unknown = await fetch(`${baseUrl(h)}/internal/v1/nothing`, { method: "POST" });
      expect(unknown.status).toBe(404);
      const get = await fetch(`${baseUrl(h)}/internal/v1/documents/snapshot`);
      expect(get.status).toBe(404);
    });

    it("never logs the secret or tokens", async () => {
      const r = await call(h, "snapshot", base());
      expect(h.logs.some((l) => l.includes(SECRET) || l.includes(r.token))).toBe(false);
      expect(h.logs.some((l) => l.includes('"internal request"'))).toBe(true);
    });
  });

  describe("authorization", () => {
    it("viewer: snapshot allowed, apply 403", async () => {
      const { page } = await newPage("paragraphs");
      expect((await snapshot(page, { sub: viewer })).status).toBe(200);
      const r = await apply(
        page,
        "v1",
        [para("x1", "no")].map((b) => ({
          op: "insert_blocks",
          position: { at: "end" },
          blocks: [b],
        })),
        { sub: viewer },
      );
      expect(r.status).toBe(403);
      expect(r.json["error"].code).toBe("forbidden");
      expect((await stored(page)).version).toBe(1);
    });

    it("non-member and wrong workspace get 404", async () => {
      const { page } = await newPage("paragraphs");
      const a = await snapshot(page, { sub: outsider });
      expect(a.status).toBe(404);
      const b = await apply(
        page,
        "o1",
        [{ op: "insert_blocks", position: { at: "end" }, blocks: [para("x2", "no")] }],
        { sub: outsider },
      );
      expect(b.status).toBe(404);
      // A member of workspace B naming the page with workspace B claims: page is not there.
      const c = await call(h, "snapshot", { sub: outsider, ws: otherWs.workspaceId, page });
      expect(c.status).toBe(404);
      expect((await snapshot(randomUUID())).status).toBe(404);
    });

    it("archived page: snapshot allowed, apply 409", async () => {
      const { page } = await newPage("paragraphs");
      await seed.archivePage(ws, page);
      expect((await snapshot(page)).status).toBe(200);
      const r = await apply(page, "ar1", [
        { op: "insert_blocks", position: { at: "end" }, blocks: [para("x3", "no")] },
      ]);
      expect(r.status).toBe(409);
      expect(r.json["error"].code).toBe("page_archived");
      expect((await stored(page)).version).toBe(1);
    });

    it("a member removed after the token was issued is denied on the next request", async () => {
      const { page } = await newPage("paragraphs");
      const temp = await seed.addMember(ws, "editor");
      expect((await snapshot(page, { sub: temp })).status).toBe(200);
      await seed.removeMember(ws, temp);
      expect((await snapshot(page, { sub: temp })).status).toBe(404);
    });
  });

  describe("snapshot", () => {
    it("returns blocks of a stored document and does not store or keep it loaded", async () => {
      const { page, name } = await newPage("nested");
      const before = (await stored(page)).version;
      const r = await snapshot(page);
      expect(r.status).toBe(200);
      expect(r.json["revision"]).toBe(before);
      expect(block(r, "a1x")).toMatchObject({
        type: "paragraph",
        text: "Level 2 deep",
        depth: 2,
        parent_block_id: "a1",
        rich: false,
        fingerprint: expect.stringMatching(/^[0-9a-f]{64}$/),
      });
      expect(block(r, "h").props).toEqual({ level: 2 });
      expect((await stored(page)).version).toBe(before);
      expect(h.server.hocuspocus.documents.has(name)).toBe(false);
    });

    it("returns an empty list for a new page", async () => {
      const { page } = await newPage();
      const r = await snapshot(page);
      expect(r.json).toEqual({ revision: 0, blocks: [] });
    });

    it("flags formatted blocks as rich", async () => {
      const { page } = await newPage("inline");
      const r = await snapshot(page);
      expect(block(r, "m1")["rich"]).toBe(true);
      expect(block(r, "l1")["rich"]).toBe(true);
      expect(block(r, "br")["rich"]).toBe(false);
    });
  });

  describe("apply", () => {
    it("inserts blocks: stored, projected, outbox event, valid layout", async () => {
      const { page } = await newPage();
      const a = randomUUID();
      const b = randomUUID();
      const c = randomUUID();
      const r = await apply(page, "ins-1", [
        {
          op: "insert_blocks",
          position: { at: "end" },
          blocks: [
            { id: a, type: "heading", props: { level: 2 }, text: "Title" },
            para(b, "Body", { children: [{ id: c, type: "bulletListItem", text: "Item" }] }),
          ],
        },
      ]);
      expect(r.status).toBe(200);
      expect(r.json["status"]).toBe("applied");
      const { version, xml, doc } = await stored(page);
      expect(r.json["revision"]).toBe(version);
      expect(version).toBe(1);
      expect(doc.getMap(CHANGESETS_MAP).has("ins-1")).toBe(true);
      expect(xml).toContain(
        `<blockcontainer id="${a}"><heading backgroundColor="default" isToggleable="false" level="2" textAlignment="left" textColor="default">Title</heading></blockcontainer>`,
      );
      expect(xml).toContain(`<blockcontainer id="${c}"><bulletlistitem`);

      const rows = await inspect.blocks(page);
      expect(rows.map((x) => [x.source_block_id, x.block_type, x.depth, x.text])).toEqual([
        [a, "heading", 0, "Title"],
        [b, "paragraph", 0, "Body"],
        [c, "bulletListItem", 1, "Item"],
      ]);
      const events = await inspect.events(page);
      expect(events.at(-1)?.payload).toMatchObject({ page_id: page, revision: version });

      const snap = await snapshot(page);
      expect(snap.json["revision"]).toBe(version);
      expect(blocksOf(snap).map((x) => x["block_id"])).toEqual([a, b, c]);
    });

    it("updates and deletes with fingerprints, and positions inserts", async () => {
      const { page } = await newPage("paragraphs");
      const s = await snapshot(page);
      const fresh = randomUUID();
      const r = await apply(page, "mix-1", [
        {
          op: "update_block",
          block_id: "p1",
          expected_fingerprint: block(s, "p1")["fingerprint"],
          block: { type: "heading", props: { level: 1 }, text: "First paragraph, now a heading" },
        },
        {
          op: "delete_block",
          block_id: "p3",
          expected_fingerprint: block(s, "p3")["fingerprint"],
        },
        {
          op: "insert_blocks",
          position: { before_block_id: "p4" },
          blocks: [para(fresh, "before last")],
        },
      ]);
      expect(r.json["status"]).toBe("applied");
      const after = await snapshot(page);
      expect(blocksOf(after).map((b) => b["block_id"])).toEqual(["p1", "p2", fresh, "p4"]);
      expect(block(after, "p1")).toMatchObject({
        type: "heading",
        text: "First paragraph, now a heading",
        props: { level: 1 },
      });
      // Untouched blocks keep their fingerprints.
      expect(block(after, "p2")["fingerprint"]).toBe(block(s, "p2")["fingerprint"]);
      expect(block(after, "p4")["fingerprint"]).toBe(block(s, "p4")["fingerprint"]);
      const rows = await inspect.blocks(page);
      expect(rows.map((x) => x.source_block_id)).toEqual(["p1", "p2", fresh, "p4"]);
    });

    it("returns conflicts without mutating (changed, missing, anchor, duplicate id)", async () => {
      const { page } = await newPage("paragraphs");
      const s = await snapshot(page);
      const before = await stored(page);
      const r = await apply(page, "conf-1", [
        {
          op: "update_block",
          block_id: "p1",
          expected_fingerprint: "a".repeat(64),
          block: { text: "x" },
        },
        { op: "delete_block", block_id: "ghost", expected_fingerprint: "b".repeat(64) },
        {
          op: "insert_blocks",
          position: { after_block_id: "missing-anchor" },
          blocks: [para(randomUUID(), "x")],
        },
        { op: "insert_blocks", position: { at: "end" }, blocks: [para("p2", "dup")] },
        {
          op: "update_block",
          block_id: "p4",
          expected_fingerprint: block(s, "p4")["fingerprint"],
          block: { text: "this one is fine but must not be applied" },
        },
      ]);
      expect(r.status).toBe(200);
      expect(r.json["status"]).toBe("conflict");
      expect(r.json["revision"]).toBe(before.version);
      expect(r.json["inverse_operations"]).toBeUndefined();
      expect(r.json["conflicts"]).toEqual([
        { index: 0, block_id: "p1", reason: "changed" },
        { index: 1, block_id: "ghost", reason: "missing" },
        { index: 2, block_id: "missing-anchor", reason: "anchor_missing" },
        { index: 3, block_id: "p2", reason: "duplicate_id" },
      ]);
      const after = await stored(page);
      expect(after.version).toBe(before.version);
      expect(after.xml).toBe(before.xml);
      expect(after.doc.getMap(CHANGESETS_MAP).has("conf-1")).toBe(false);
    });

    it("conflicts on a block changed since the snapshot", async () => {
      const { page } = await newPage("paragraphs");
      const s = await snapshot(page);
      const fp = block(s, "p2")["fingerprint"];
      const first = await apply(page, "chg-1", [
        { op: "update_block", block_id: "p2", expected_fingerprint: fp, block: { text: "first" } },
      ]);
      expect(first.json["status"]).toBe("applied");
      const second = await apply(page, "chg-2", [
        { op: "update_block", block_id: "p2", expected_fingerprint: fp, block: { text: "stale" } },
      ]);
      expect(second.json).toMatchObject({
        status: "conflict",
        conflicts: [{ index: 0, block_id: "p2", reason: "changed" }],
      });
      expect(block(await snapshot(page), "p2")["text"]).toBe("first");
    });

    it("is idempotent per changeset id and survives the document being unloaded", async () => {
      const { page, name } = await newPage("paragraphs");
      const id = randomUUID();
      const ops = [{ op: "insert_blocks", position: { at: "end" }, blocks: [para(id, "once")] }];
      const first = await apply(page, "idem-1", ops);
      expect(first.json["status"]).toBe("applied");
      expect(h.server.hocuspocus.documents.has(name)).toBe(false);
      const versionAfter = (await stored(page)).version;
      const again = await apply(page, "idem-1", ops);
      expect(again.json).toEqual({
        status: "already_applied",
        revision: versionAfter,
        inverse_operations: first.json["inverse_operations"],
      });
      expect((await stored(page)).version).toBe(versionAfter);
      const ids = blocksOf(await snapshot(page)).filter((b) => b["block_id"] === id);
      expect(ids).toHaveLength(1);
    });

    it("undo through the inverse restores formatting, links and order exactly", async () => {
      const { page } = await newPage("inline");
      const original = await stored(page);
      const s = await snapshot(page);
      const r = await apply(page, "undo-1", [
        {
          op: "update_block",
          block_id: "m1",
          expected_fingerprint: block(s, "m1")["fingerprint"],
          block: { text: "Rewritten" },
        },
        { op: "delete_block", block_id: "l1", expected_fingerprint: block(s, "l1")["fingerprint"] },
        { op: "insert_blocks", position: { at: "start" }, blocks: [para(randomUUID(), "top")] },
      ]);
      expect(r.json["status"]).toBe("applied");
      const changed = await stored(page);
      expect(changed.xml).not.toBe(original.xml);
      expect(changed.xml).not.toContain("<bold>bold</bold>");

      const undo = await apply(page, "undo-1-inverse", r.json["inverse_operations"]);
      expect(undo.json["status"]).toBe("applied");
      const restored = await stored(page);
      expect(restored.xml).toBe(original.xml);
      const rows = await inspect.blocks(page);
      expect(rows.map((x) => x.source_block_id)).toEqual(
        docFrom(fixtureState("inline"))
          .getXmlFragment(DOCUMENT_FRAGMENT)
          .toArray()
          .flatMap((g) => (g as Y.XmlElement).toArray())
          .map((c) => (c as Y.XmlElement).getAttribute("id")),
      );

      // Redo: the inverse of the undo re-applies the change.
      const redo = await apply(page, "undo-1-redo", undo.json["inverse_operations"]);
      expect(redo.json["status"]).toBe("applied");
      expect((await stored(page)).xml).toBe(changed.xml);
    });

    it("undo conflicts after a later user edit and leaves the document untouched", async () => {
      const { page, name } = await newPage("paragraphs");
      const s = await snapshot(page);
      const r = await apply(page, "late-1", [
        {
          op: "update_block",
          block_id: "p2",
          expected_fingerprint: block(s, "p2")["fingerprint"],
          block: { text: "Agent text" },
        },
      ]);
      expect(r.json["status"]).toBe("applied");

      // The user keeps typing in that block through the real WebSocket path.
      const client = await open(name, editor);
      const fragment = client.doc.getXmlFragment(DOCUMENT_FRAGMENT);
      const container = (fragment.toArray()[0] as Y.XmlElement).toArray()[1] as Y.XmlElement;
      expect(container.getAttribute("id")).toBe("p2");
      ((container.toArray()[0] as Y.XmlElement).toArray()[0] as Y.XmlText).insert(5, " + user");
      await waitFor(
        async () => (await snapshot(page)).json["blocks"][1]["text"] === "Agent + user text",
      );
      client.provider.destroy();
      opened.length = 0;
      await waitFor(() => !h.server.hocuspocus.documents.has(name));
      const before = await stored(page);

      const undo = await apply(page, "late-1-undo", r.json["inverse_operations"]);
      expect(undo.json).toMatchObject({
        status: "conflict",
        conflicts: [{ index: 0, block_id: "p2", reason: "changed" }],
      });
      expect((await stored(page)).xml).toBe(before.xml);
      expect(before.xml).toContain("Agent + user text");
    });

    it("serializes concurrent applies to one document", async () => {
      const { page } = await newPage("paragraphs");
      const newIds = Array.from({ length: 8 }, () => randomUUID());
      const results = await Promise.all(
        newIds.map((id, i) =>
          apply(page, `par-${String(i)}`, [
            { op: "insert_blocks", position: { at: "end" }, blocks: [para(id, `n${String(i)}`)] },
          ]),
        ),
      );
      expect(results.map((x) => x.json["status"])).toEqual(Array(8).fill("applied"));
      const revisions = results.map((x) => x.json["revision"] as number);
      expect(new Set(revisions).size).toBe(8);
      const final = await stored(page);
      expect(Math.max(...revisions)).toBe(final.version);
      const snap = await snapshot(page);
      for (const id of newIds) expect(block(snap, id)).toBeDefined();
      expect(blocksOf(snap)).toHaveLength(12);
      expect((await inspect.blocks(page)).map((x) => x.source_block_id).sort()).toEqual(
        blocksOf(snap)
          .map((b) => b["block_id"] as string)
          .sort(),
      );
    });

    it("lets exactly one of two concurrent edits of the same block win", async () => {
      const { page } = await newPage("paragraphs");
      const s = await snapshot(page);
      const fp = block(s, "p1")["fingerprint"];
      const results = await Promise.all(
        ["A", "B"].map((t) =>
          apply(page, `race-${t}`, [
            {
              op: "update_block",
              block_id: "p1",
              expected_fingerprint: fp,
              block: { text: `edited ${t}` },
            },
          ]),
        ),
      );
      expect(results.map((x) => x.json["status"]).sort()).toEqual(["applied", "conflict"]);
      const winner = results.findIndex((x) => x.json["status"] === "applied");
      expect(block(await snapshot(page), "p1")["text"]).toBe(`edited ${winner === 0 ? "A" : "B"}`);
    });
  });

  describe("live consistency with a connected editor", () => {
    it("propagates the change, keeps the user's edit, projects both and emits the outbox event", async () => {
      const { page, name } = await newPage("paragraphs");
      const client = await open(name, editor);
      expect(client.outcome).toBe("synced");
      const fragment = client.doc.getXmlFragment(DOCUMENT_FRAGMENT);
      const containers = (): Y.XmlElement[] =>
        (fragment.toArray()[0] as Y.XmlElement).toArray() as Y.XmlElement[];
      const textOf = (index: number): Y.XmlText =>
        (containers()[index]?.toArray()[0] as Y.XmlElement).toArray()[0] as Y.XmlText;

      // The user types into block A (p1) ...
      textOf(0).insert(5, " (user)");
      await waitFor(async () =>
        (await snapshot(page)).json["blocks"][0]["text"].includes("(user)"),
      );

      // ... and the service changes block B (p3) and adds one after it.
      const s = await snapshot(page);
      const added = randomUUID();
      const r = await apply(page, "live-1", [
        {
          op: "update_block",
          block_id: "p3",
          expected_fingerprint: block(s, "p3")["fingerprint"],
          block: { text: "Changed by the agent" },
        },
        { op: "insert_blocks", position: { after_block_id: "p3" }, blocks: [para(added, "New")] },
      ]);
      expect(r.json["status"]).toBe("applied");

      // The connected provider receives B's change and the inserted block; A's edit survives.
      await waitFor(() => containers().length === 5);
      await waitFor(() => textOf(2).toString().includes("Changed by the agent"));
      expect(containers()[3]?.getAttribute("id")).toBe(added);
      expect(textOf(0).toString()).toContain("(user)");
      expect(h.server.hocuspocus.documents.has(name)).toBe(true); // kept loaded for the client

      // Stored state, projection and outbox reflect both.
      const final = await stored(page);
      expect(r.json["revision"]).toBe(final.version);
      expect(final.xml).toContain("(user)");
      expect(final.xml).toContain("Changed by the agent");
      const rows = await inspect.blocks(page);
      expect(rows.map((x) => x.source_block_id)).toEqual(["p1", "p2", "p3", added, "p4"]);
      expect(rows[0]?.text).toContain("(user)");
      expect(rows[2]?.text).toBe("Changed by the agent");
      expect(rows[0]?.source_revision).toBeLessThanOrEqual(final.version);
      const events = await inspect.events(page);
      expect(events.at(-1)?.payload).toMatchObject({ revision: final.version, block_count: 5 });
      expect(await inspect.status(page)).toMatchObject({ projected_revision: final.version });

      // The editor keeps working afterwards: a further user edit is stored normally.
      textOf(4).insert(0, ">> ");
      await waitFor(async () => (await stored(page)).xml.includes(">> "));
      expect((await stored(page)).version).toBeGreaterThan(final.version);
    });
  });
});
