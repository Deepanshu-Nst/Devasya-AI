import * as Y from "yjs";
import pg from "pg";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { withTransaction } from "../../src/db.js";
import { formatDocumentName } from "../../src/document-name.js";
import { createLogger } from "../../src/logger.js";
import { DocumentNotFoundError, PostgresDocumentStore } from "../../src/persistence.js";
import { applyProjection } from "../../src/projection/apply.js";
import { projectDocument } from "../../src/projection/project.js";
import { rebuildProjection } from "../../src/projection/rebuild.js";
import { writeProjection } from "../../src/projection/write.js";
import type { ProjectedBlock } from "../../src/projection/types.js";
import { COLLAB_URL, Seeder, type SeededWorkspace } from "../support/db.js";
import { docFrom, fixtureState, project } from "./helpers.js";
import { Inspector, type BlockRow } from "./pg.js";

const docName = (ws: string, page: string): string =>
  formatDocumentName({ workspaceId: ws, pageId: page });

/** Row content that a rebuild must reproduce exactly. */
const content = (rows: BlockRow[]): Partial<BlockRow>[] =>
  rows.map((row) => {
    const copy: Partial<BlockRow> = { ...row };
    delete copy.source_revision;
    return copy;
  });

describe("block projection in the store transaction (PostgreSQL, devasya_collab)", () => {
  const seed = new Seeder();
  const pool = new pg.Pool({ connectionString: COLLAB_URL, max: 6 });
  const logs: string[] = [];
  const logger = createLogger("debug", (line) => logs.push(line));
  const reports: unknown[] = [];
  const reporter = { capture: (e: unknown) => reports.push(e), close: () => Promise.resolve() };
  const store = new PostgresDocumentStore(pool, { logger, reporter });
  let ws: SeededWorkspace;
  let other: SeededWorkspace;
  let inspect: Inspector;

  beforeAll(async () => {
    ws = await seed.createWorkspace();
    other = await seed.createWorkspace();
    inspect = new Inspector(seed, ws);
  });
  afterAll(async () => {
    await inspect.close();
    await pool.end();
    await seed.close();
  });

  const newPage = async (): Promise<{ page: string; name: string }> => {
    const page = await seed.createPage(ws);
    return { page, name: docName(ws.workspaceId, page) };
  };

  it("writes state, version, blocks, status and the outbox event together", async () => {
    const { page, name } = await newPage();
    const state = fixtureState("headings");
    await store.store(name, state);

    const doc = await seed.readDocument(page);
    expect(doc.version).toBe(1);
    expect(Buffer.from(doc.state ?? new Uint8Array()).equals(Buffer.from(state))).toBe(true);

    const expected = project(state, page);
    const rows = await inspect.blocks(page);
    expect(rows).toHaveLength(expected.length);
    rows.forEach((row, i) => {
      const want = expected[i] as ProjectedBlock;
      expect(row).toMatchObject({
        id: want.id,
        source_block_id: want.sourceBlockId,
        block_type: want.blockType,
        parent_block_id: want.parentId,
        position: want.position,
        ordinal: want.ordinal,
        depth: want.depth,
        text: want.text,
        heading_path: want.headingPath,
        heading_context: want.headingContext,
        properties: want.properties,
        source_revision: 1,
        content_hash: want.contentHash.toString("hex"),
      });
    });
    expect(await inspect.status(page)).toEqual({
      status: "pending",
      projected_revision: 1,
      block_count: expected.length,
      failed_stage: null,
      last_error: null,
    });
    expect(await inspect.events(page)).toEqual([
      {
        event_type: "page.projection.updated",
        actor_user_id: null,
        aggregate_type: "page",
        payload: { page_id: page, revision: 1, block_count: expected.length, v: 1 },
      },
    ]);
  });

  it("projects nested documents with parent links and deletes removed blocks", async () => {
    const { page, name } = await newPage();
    await store.store(name, fixtureState("edited-v1"));
    const v1 = await inspect.blocks(page);
    expect(v1.map((r) => r.source_block_id)).toEqual(["e-h", "e1", "e2", "e3", "e4"]);

    await store.store(name, fixtureState("edited-v2"));
    const v2 = await inspect.blocks(page);
    expect(v2.map((r) => r.source_block_id)).toEqual(["e-h", "e1", "e3", "e6", "e4", "e5"]);
    const byId = Object.fromEntries(v2.map((r) => [r.source_block_id, r]));
    expect(byId["e6"]?.parent_block_id).toBe(byId["e3"]?.id);
    expect(byId["e6"]?.depth).toBe(1);
    expect((await seed.readDocument(page)).version).toBe(2);

    // Unchanged rows keep their old source_revision; inserted and changed rows get 2.
    expect(byId["e-h"]?.source_revision).toBe(1);
    for (const id of ["e1", "e3", "e4", "e5", "e6"]) expect(byId[id]?.source_revision).toBe(2);
    expect(byId["e1"]?.id).toBe(v1.find((r) => r.source_block_id === "e1")?.id);
    expect(await inspect.status(page)).toMatchObject({ projected_revision: 2, block_count: 6 });
    expect((await inspect.events(page)).map((e) => e.payload["revision"])).toEqual([1, 2]);
  });

  it("storing identical state bumps the revision but rewrites no block", async () => {
    const { page, name } = await newPage();
    await store.store(name, fixtureState("nested"));
    const before = await inspect.blocks(page);
    await store.store(name, fixtureState("nested"));
    const after = await inspect.blocks(page);
    expect(after).toEqual(before);
    expect(after.every((r) => r.source_revision === 1)).toBe(true);
    expect(await inspect.status(page)).toMatchObject({ projected_revision: 2, status: "pending" });
  });

  it("re-parenting a child away from a deleted parent keeps the child", async () => {
    const { page, name } = await newPage();
    const make = (build: (root: Y.XmlElement) => void): Uint8Array => {
      const doc = new Y.Doc();
      const root = new Y.XmlElement("blockGroup");
      doc.getXmlFragment("document-store").insert(0, [root]);
      build(root);
      return Y.encodeStateAsUpdate(doc);
    };
    const container = (id: string, text: string, kids?: Y.XmlElement[]): Y.XmlElement => {
      const c = new Y.XmlElement("blockContainer");
      c.setAttribute("id", id);
      const p = new Y.XmlElement("paragraph");
      c.insert(0, [p]);
      p.insert(0, [new Y.XmlText(text)]);
      if (kids !== undefined) {
        const g = new Y.XmlElement("blockGroup");
        c.insert(1, [g]);
        g.insert(0, kids);
      }
      return c;
    };
    await store.store(
      name,
      make((r) => {
        r.insert(0, [container("parent", "p", [container("kid", "k")])]);
      }),
    );
    expect((await inspect.blocks(page)).map((r) => r.source_block_id)).toEqual(["parent", "kid"]);
    // The parent is deleted, the child stays at the top level: cascade must not take it along.
    await store.store(
      name,
      make((r) => {
        r.insert(0, [container("kid", "k")]);
      }),
    );
    const rows = await inspect.blocks(page);
    expect(rows.map((r) => [r.source_block_id, r.parent_block_id, r.depth])).toEqual([
      ["kid", null, 0],
    ]);
  });

  it("rolls back everything on infrastructure errors", async () => {
    const { page, name } = await newPage();
    await store.store(name, fixtureState("paragraphs"));
    const failing = {
      query: pool.query.bind(pool),
      connect: async () => {
        const client = await pool.connect();
        const query = client.query.bind(client) as (
          text: string,
          values?: unknown[],
        ) => Promise<unknown>;
        return {
          query: (text: string, values?: unknown[]) => {
            if (text.includes("INSERT INTO outbox_events")) {
              return Promise.reject(Object.assign(new Error("timeout"), { code: "57014" }));
            }
            return query(text, values);
          },
          release: (d?: boolean) => {
            client.release(d);
          },
        };
      },
    } as unknown as ConstructorParameters<typeof PostgresDocumentStore>[0];
    const broken = new PostgresDocumentStore(failing, { logger, reporter });
    await expect(broken.store(name, fixtureState("lists"))).rejects.toThrow("timeout");
    const doc = await seed.readDocument(page);
    expect(doc.version).toBe(1);
    expect(
      Buffer.from(doc.state ?? new Uint8Array()).equals(Buffer.from(fixtureState("paragraphs"))),
    ).toBe(true);
    expect((await inspect.blocks(page)).map((r) => r.source_block_id)).toEqual([
      "p1",
      "p2",
      "p3",
      "p4",
    ]);
    expect(await inspect.events(page)).toHaveLength(1);
  });

  it("throws DocumentNotFoundError for a missing document row", async () => {
    const page = await seed.createPageWithoutDocument(ws);
    await expect(store.store(docName(ws.workspaceId, page), new Uint8Array())).rejects.toThrow(
      DocumentNotFoundError,
    );
    expect(await inspect.status(page)).toBeUndefined();
  });

  it("serializes concurrent stores: the blocks always match the stored state", async () => {
    const { page, name } = await newPage();
    const states = ["paragraphs", "headings", "lists", "nested", "table", "inline"].map(
      fixtureState,
    );
    await Promise.all(states.map((s) => store.store(name, s)));
    const doc = await seed.readDocument(page);
    expect(doc.version).toBe(6);
    const expected = projectDocument(docFrom(doc.state ?? new Uint8Array()), page);
    const rows = await inspect.blocks(page);
    expect(rows.map((r) => r.id)).toEqual(expected.map((b) => b.id));
    expect(content(rows).map((r) => r.content_hash)).toEqual(
      expected.map((b) => b.contentHash.toString("hex")),
    );
    expect(await inspect.status(page)).toMatchObject({ projected_revision: 6, status: "pending" });
    // created_at is the transaction start time, so compare as a set of revisions.
    const revisions = (await inspect.events(page)).map((e) => Number(e.payload["revision"]));
    expect(revisions.sort((a, b) => a - b)).toEqual([1, 2, 3, 4, 5, 6]);
  });

  describe("projection failures", () => {
    const SECRET = "TOP-SECRET-DOCUMENT-TEXT";
    const secretDoc = (): Uint8Array => {
      const d = new Y.Doc();
      d.getText("x").insert(0, SECRET);
      return Y.encodeStateAsUpdate(d);
    };

    it("keeps the Yjs state and version, marks the status failed and writes no event", async () => {
      const { page, name } = await newPage();
      await store.store(name, fixtureState("paragraphs"));
      const boom = new PostgresDocumentStore(pool, {
        logger,
        reporter,
        project: () => {
          throw new RangeError(`bad ${SECRET}`);
        },
      });
      const state = fixtureState("lists");
      await boom.store(name, state);

      const doc = await seed.readDocument(page);
      expect(doc.version).toBe(2);
      expect(Buffer.from(doc.state ?? new Uint8Array()).equals(Buffer.from(state))).toBe(true);
      // The previous projection stays; only the status says it is behind.
      expect((await inspect.blocks(page)).map((r) => r.source_block_id)).toEqual([
        "p1",
        "p2",
        "p3",
        "p4",
      ]);
      expect(await inspect.status(page)).toMatchObject({
        status: "failed",
        failed_stage: "projection",
        last_error: "RangeError",
        projected_revision: 1,
      });
      expect(await inspect.events(page)).toHaveLength(1);
      const failure = logs.filter((l) => l.includes("block projection failed")).at(-1) ?? "";
      expect(failure).toContain("RangeError");
      expect(logs.join("\n")).not.toContain(SECRET);

      // The next good store recovers the projection.
      await store.store(name, state);
      expect(await inspect.status(page)).toMatchObject({
        status: "pending",
        failed_stage: null,
        last_error: null,
        projected_revision: 3,
      });
      expect((await inspect.blocks(page)).map((r) => r.source_block_id)).toContain("tg1");
    });

    it("records a failed status for a first-ever projection failure", async () => {
      const { page, name } = await newPage();
      const boom = new PostgresDocumentStore(pool, {
        logger,
        reporter,
        project: () => {
          throw new TypeError("x");
        },
      });
      await boom.store(name, secretDoc());
      expect(await inspect.status(page)).toMatchObject({ status: "failed", projected_revision: 0 });
      expect((await seed.readDocument(page)).version).toBe(1);
      expect(await inspect.events(page)).toHaveLength(0);
    });

    it("treats database-rejected rows as projection failures (savepoint rollback)", async () => {
      const { page, name } = await newPage();
      await store.store(name, fixtureState("paragraphs"));
      const bad = new PostgresDocumentStore(pool, {
        logger,
        reporter,
        project: (doc, pageId) =>
          projectDocument(doc, pageId).map((b, i) => (i === 1 ? { ...b, depth: 999 } : b)),
      });
      await bad.store(name, fixtureState("lists"));
      expect((await seed.readDocument(page)).version).toBe(2);
      expect((await inspect.blocks(page)).map((r) => r.source_block_id)).toEqual([
        "p1",
        "p2",
        "p3",
        "p4",
      ]);
      expect(await inspect.status(page)).toMatchObject({
        status: "failed",
        failed_stage: "projection",
      });
      expect(await inspect.events(page)).toHaveLength(1);
    });
  });

  describe("stale projections", () => {
    it("cannot overwrite a newer projection", async () => {
      const { page, name } = await newPage();
      await store.store(name, fixtureState("edited-v1"));
      await store.store(name, fixtureState("edited-v2"));
      const before = await inspect.blocks(page);

      // A projection of revision 1 arriving after revision 2 was projected.
      const staleBlocks = project(fixtureState("edited-v1"), page);
      const result = await withTransaction(pool, (tx) =>
        writeProjection(tx, {
          workspaceId: ws.workspaceId,
          pageId: page,
          revision: 1,
          blocks: staleBlocks,
        }),
      );
      expect(result.written).toBe(false);
      const outcome = await withTransaction(pool, (tx) =>
        applyProjection(
          tx,
          {
            workspaceId: ws.workspaceId,
            pageId: page,
            revision: 1,
            state: fixtureState("edited-v1"),
          },
          { logger, reporter },
        ),
      );
      expect(outcome.status).toBe("stale");
      expect(await inspect.blocks(page)).toEqual(before);
      expect(await inspect.status(page)).toMatchObject({ projected_revision: 2, block_count: 6 });
      expect(await inspect.events(page)).toHaveLength(2);
    });

    it("a store racing a rebuild leaves the newest state projected", async () => {
      const { page, name } = await newPage();
      await store.store(name, fixtureState("paragraphs"));
      const scope = { workspaceId: ws.workspaceId, pageId: page };
      await Promise.all([
        rebuildProjection(pool, scope, { logger, reporter }),
        store.store(name, fixtureState("lists")),
        rebuildProjection(pool, scope, { logger, reporter }),
        store.store(name, fixtureState("nested")),
      ]);
      const doc = await seed.readDocument(page);
      const expected = projectDocument(docFrom(doc.state ?? new Uint8Array()), page);
      expect((await inspect.blocks(page)).map((r) => r.id)).toEqual(expected.map((b) => b.id));
      expect((await inspect.status(page))?.projected_revision).toBe(doc.version);
    });
  });

  describe("rebuild", () => {
    const wipe = async (page: string): Promise<void> => {
      await pool.query("DELETE FROM blocks WHERE page_id = $1", [page]);
    };

    it("reproduces identical rows without bumping the version, and is idempotent", async () => {
      const { page, name } = await newPage();
      await store.store(name, fixtureState("headings"));
      await store.store(name, fixtureState("nested"));
      const before = await inspect.blocks(page);
      const version = (await seed.readDocument(page)).version;
      const deps = { logger, reporter };
      const scope = { workspaceId: ws.workspaceId, pageId: page };

      await wipe(page);
      const first = await rebuildProjection(pool, scope, deps);
      expect(first).toMatchObject({ pages: 1, projected: 1, failed: 0 });
      const rebuilt = await inspect.blocks(page);
      expect(content(rebuilt)).toEqual(content(before));
      expect(rebuilt.every((r) => r.source_revision === version)).toBe(true);
      expect((await seed.readDocument(page)).version).toBe(version);
      expect(await inspect.status(page)).toMatchObject({
        projected_revision: version,
        status: "pending",
      });

      const events = (await inspect.events(page)).length;
      await rebuildProjection(pool, scope, deps);
      expect(await inspect.blocks(page)).toEqual(rebuilt);
      expect((await inspect.events(page)).length).toBe(events + 1);
      const last = (await inspect.events(page)).at(-1);
      expect(last?.payload).toMatchObject({ revision: version, v: 1 });
    });

    it("keeps unchanged rows' source_revision when nothing differs", async () => {
      const { page, name } = await newPage();
      await store.store(name, fixtureState("lists"));
      await store.store(name, fixtureState("lists"));
      const before = await inspect.blocks(page);
      await rebuildProjection(
        pool,
        { workspaceId: ws.workspaceId, pageId: page },
        { logger, reporter },
      );
      expect(await inspect.blocks(page)).toEqual(before);
    });

    it("is limited to its scope", async () => {
      const a = await newPage();
      const b = await newPage();
      const foreignPage = await seed.createPage(other);
      await store.store(a.name, fixtureState("lists"));
      await store.store(b.name, fixtureState("lists"));
      await wipe(a.page);
      await wipe(b.page);

      // One page of the workspace.
      const one = await rebuildProjection(
        pool,
        { workspaceId: ws.workspaceId, pageId: a.page },
        { logger, reporter },
      );
      expect(one.pages).toBe(1);
      expect(await inspect.blocks(a.page)).not.toHaveLength(0);
      expect(await inspect.blocks(b.page)).toHaveLength(0);

      // A page id from another workspace does not match this workspace.
      const wrong = await rebuildProjection(
        pool,
        { workspaceId: ws.workspaceId, pageId: foreignPage },
        { logger, reporter },
      );
      expect(wrong).toMatchObject({ pages: 1, missing: 1, projected: 0 });
      expect(await inspect.status(foreignPage)).toBeUndefined();

      // The whole workspace.
      const all = await rebuildProjection(
        pool,
        { workspaceId: ws.workspaceId },
        { logger, reporter },
      );
      expect(all.failed).toBe(0);
      expect(all.projected).toBeGreaterThanOrEqual(2);
      expect(await inspect.blocks(b.page)).not.toHaveLength(0);
    });

    it("projects documents that were never stored as empty", async () => {
      const page = await seed.createPage(ws);
      const summary = await rebuildProjection(
        pool,
        { workspaceId: ws.workspaceId, pageId: page },
        { logger, reporter },
      );
      expect(summary.projected).toBe(1);
      expect(await inspect.blocks(page)).toEqual([]);
      expect(await inspect.status(page)).toMatchObject({
        projected_revision: 0,
        block_count: 0,
        status: "pending",
      });
    });
  });
});
