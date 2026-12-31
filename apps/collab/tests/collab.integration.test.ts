import { randomUUID } from "node:crypto";
import * as Y from "yjs";
import { afterAll, afterEach, beforeAll, describe, expect, it } from "vitest";
import { generateKeyPair } from "jose";
import { Seeder, type SeededWorkspace } from "./support/db.js";
import {
  FRAGMENT,
  connect,
  docName,
  startHarness,
  testConfig,
  waitFor,
  type ConnectResult,
  type Harness,
} from "./support/harness.js";
import { createTestKeys, signToken, type TestKeys } from "./support/jwt.js";

const text = (doc: Y.Doc): string => doc.getXmlFragment(FRAGMENT).toJSON();
const write = (doc: Y.Doc, value: string): void => {
  doc.getXmlFragment(FRAGMENT).insert(0, [new Y.XmlText(value)]);
};

describe("collab server with Postgres", () => {
  const seed = new Seeder();
  let keys: TestKeys;
  let h: Harness;
  let wsA: SeededWorkspace;
  let wsB: SeededWorkspace;
  let editor: string;
  let viewer: string;
  let pageA: string;
  const opened: ConnectResult[] = [];

  const token = (sub: string, o: Partial<Parameters<typeof signToken>[1]> = {}): Promise<string> =>
    signToken(keys, { sub, ...o });
  const open = async (name: string, tok: string, doc?: Y.Doc): Promise<ConnectResult> => {
    const r = await connect(h.url, name, tok, doc === undefined ? {} : { doc });
    opened.push(r);
    return r;
  };

  beforeAll(async () => {
    keys = await createTestKeys();
    h = await startHarness({ keys });
    wsA = await seed.createWorkspace();
    wsB = await seed.createWorkspace();
    editor = await seed.addMember(wsA, "editor");
    viewer = await seed.addMember(wsA, "viewer");
    pageA = await seed.createPage(wsA);
  });

  afterEach(() => {
    for (const r of opened.splice(0)) r.provider.destroy();
  });

  afterAll(async () => {
    await h.stop();
    await seed.close();
  });

  it("authenticates, syncs and persists binary Yjs state", async () => {
    const page = await seed.createPage(wsA);
    const name = docName(wsA.workspaceId, page);
    const r = await open(name, await token(editor));
    expect(r.outcome).toBe("synced");
    expect(r.readOnly).toBe(false);
    write(r.doc, "hello binary");
    await waitFor(async () => (await seed.readDocument(page)).version >= 1);

    const { state, version } = await seed.readDocument(page);
    expect(version).toBeGreaterThanOrEqual(1);
    expect(state).not.toBeNull();
    const bytes = state ?? new Uint8Array();
    // Native Yjs update, not JSON.
    const parse = (): unknown => JSON.parse(Buffer.from(bytes).toString("utf8")) as unknown;
    expect(parse).toThrow();
    const restored = new Y.Doc();
    Y.applyUpdate(restored, bytes);
    expect(text(restored)).toContain("hello binary");
    expect(h.logs.some((l) => l.includes('"connection authenticated"') && l.includes(editor))).toBe(
      true,
    );
  });

  it("never logs tokens", async () => {
    const tok = await token(editor);
    await open(docName(wsA.workspaceId, pageA), tok);
    expect(h.logs.some((l) => l.includes(tok))).toBe(false);
  });

  describe("rejections", () => {
    const name = (): string => docName(wsA.workspaceId, pageA);

    it("invalid signature", async () => {
      const other = await generateKeyPair("ES256");
      const r = await open(name(), await token(editor, { privateKey: other.privateKey }));
      expect(r.outcome).toBe("denied");
    });

    it("expired token", async () => {
      const r = await open(name(), await token(editor, { expiresInSeconds: -120 }));
      expect(r.outcome).toBe("denied");
    });

    it("wrong issuer and audience", async () => {
      expect(
        (await open(name(), await token(editor, { issuer: "http://evil/auth/v1" }))).outcome,
      ).toBe("denied");
      expect((await open(name(), await token(editor, { audience: "other" }))).outcome).toBe(
        "denied",
      );
    });

    it.each(["service_role", "anon"])("role %s", async (role) => {
      expect((await open(name(), await token(editor, { role }))).outcome).toBe("denied");
    });

    it("anonymous account", async () => {
      const r = await open(name(), await token(editor, { extra: { is_anonymous: true } }));
      expect(r.outcome).toBe("denied");
    });

    it("empty token", async () => {
      expect((await open(name(), "")).outcome).toBe("denied");
    });

    it("malformed document name", async () => {
      const r = await open(`workspace:${wsA.workspaceId}:page:${pageA}`, await token(editor));
      expect(r.outcome).toBe("denied");
    });

    it("nonexistent page", async () => {
      const r = await open(docName(wsA.workspaceId, randomUUID()), await token(editor));
      expect(r.outcome).toBe("denied");
    });

    it("archived page", async () => {
      const page = await seed.createPage(wsA);
      await seed.archivePage(wsA, page);
      const r = await open(docName(wsA.workspaceId, page), await token(editor));
      expect(r.outcome).toBe("denied");
    });

    it("non-member of the workspace", async () => {
      const r = await open(name(), await token(wsB.ownerId));
      expect(r.outcome).toBe("denied");
    });

    it("A's page id under B's workspace in the name (user B and user A)", async () => {
      const mismatched = docName(wsB.workspaceId, pageA);
      expect((await open(mismatched, await token(wsB.ownerId))).outcome).toBe("denied");
      expect((await open(mismatched, await token(wsA.ownerId))).outcome).toBe("denied");
    });

    it("page row without a document row", async () => {
      const page = await seed.createPageWithoutDocument(wsA);
      const r = await open(docName(wsA.workspaceId, page), await token(editor));
      expect(r.outcome).toBe("denied");
    });

    it("never exposes content to a rejected connection", async () => {
      const page = await seed.createPage(wsA);
      const ok = await open(docName(wsA.workspaceId, page), await token(editor));
      write(ok.doc, "secret content");
      await waitFor(async () => (await seed.readDocument(page)).version >= 1);
      const bad = await open(docName(wsA.workspaceId, page), await token(wsB.ownerId));
      expect(bad.outcome).toBe("denied");
      expect(text(bad.doc)).toBe("");
    });
  });

  it("viewer connects read-only and cannot modify the document", async () => {
    const page = await seed.createPage(wsA);
    const name = docName(wsA.workspaceId, page);
    const ed = await open(name, await token(editor));
    write(ed.doc, "original");
    await waitFor(async () => (await seed.readDocument(page)).version >= 1);
    const before = await seed.readDocument(page);

    const vw = await open(name, await token(viewer));
    expect(vw.outcome).toBe("synced");
    expect(vw.readOnly).toBe(true);
    expect(text(vw.doc)).toContain("original");

    write(vw.doc, "VIEWER EDIT");
    await new Promise((r) => setTimeout(r, 600));

    expect(text(ed.doc)).not.toContain("VIEWER EDIT");
    const live = h.server.hocuspocus.documents.get(name);
    expect(live === undefined ? "" : live.getXmlFragment(FRAGMENT).toJSON()).not.toContain(
      "VIEWER EDIT",
    );
    const after = await seed.readDocument(page);
    expect(after.version).toBe(before.version);
    expect(
      Buffer.from(after.state ?? new Uint8Array()).equals(Buffer.from(before.state ?? [])),
    ).toBe(true);
  });

  it("converges across multiple connections", async () => {
    const page = await seed.createPage(wsA);
    const name = docName(wsA.workspaceId, page);
    const a = await open(name, await token(wsA.ownerId));
    const b = await open(name, await token(editor));
    write(a.doc, "from-a ");
    await waitFor(() => text(b.doc).includes("from-a"));
    write(b.doc, "from-b ");
    await waitFor(() => text(a.doc).includes("from-b"));
    await waitFor(() => text(a.doc) === text(b.doc));
    expect(text(a.doc)).toContain("from-a");
    expect(text(a.doc)).toContain("from-b");
  });

  it("allows only allow-listed origins for WebSocket upgrades", async () => {
    const attempt = (origin: string | null): Promise<string> =>
      new Promise((resolve) => {
        const ws =
          origin === null
            ? new WebSocket(h.url)
            : new WebSocket(h.url, { headers: { Origin: origin } });
        ws.addEventListener("open", () => {
          ws.close();
          resolve("open");
        });
        ws.addEventListener("error", () => {
          resolve("rejected");
        });
      });
    expect(await attempt("http://localhost:3000")).toBe("open");
    expect(await attempt("http://evil.example")).toBe("rejected");
    expect(await attempt(null)).toBe("rejected");
    expect(h.logs.some((l) => l.includes("origin_not_allowed"))).toBe(true);
  });

  it("serves /health and /ready", async () => {
    const base = h.url.replace("ws://", "http://");
    expect((await fetch(`${base}/health`)).status).toBe(200);
    const ready = await fetch(`${base}/ready`);
    expect(ready.status).toBe(200);
    const body = (await ready.json()) as {
      status: string;
      access: { listener: { state: string } };
    };
    expect(body.status).toBe("ready");
    expect(typeof body.access.listener.state).toBe("string");
  });
});

describe("persistence lifecycle", () => {
  const seed = new Seeder();
  let keys: TestKeys;
  let ws: SeededWorkspace;

  beforeAll(async () => {
    keys = await createTestKeys();
    ws = await seed.createWorkspace();
  });
  afterAll(async () => {
    await seed.close();
  });

  it("destroy() flushes pending debounced stores", async () => {
    const h = await startHarness({
      keys,
      config: testConfig({
        COLLAB_STORE_DEBOUNCE_MS: "30000",
        COLLAB_STORE_MAX_DEBOUNCE_MS: "60000",
      }),
    });
    const page = await seed.createPage(ws);
    const name = docName(ws.workspaceId, page);
    const r = await connect(h.url, name, await signToken(keys, { sub: ws.ownerId }));
    write(r.doc, "flush me");
    await waitFor(() => {
      const live = h.server.hocuspocus.documents.get(name);
      return live?.getXmlFragment(FRAGMENT).toJSON().includes("flush me") ?? false;
    });
    expect((await seed.readDocument(page)).version).toBe(0);
    await h.stop();
    r.provider.destroy();
    const saved = await seed.readDocument(page);
    expect(saved.version).toBeGreaterThanOrEqual(1);
    const restored = new Y.Doc();
    Y.applyUpdate(restored, saved.state ?? new Uint8Array());
    expect(text(restored)).toContain("flush me");
  });

  it("restores content from Postgres after a restart", async () => {
    const page = await seed.createPage(ws);
    const name = docName(ws.workspaceId, page);
    const tok = await signToken(keys, { sub: ws.ownerId });

    const first = await startHarness({ keys });
    const a = await connect(first.url, name, tok);
    write(a.doc, "survives restart");
    await waitFor(async () => (await seed.readDocument(page)).version >= 1);
    a.provider.destroy();
    await first.stop();

    const second = await startHarness({ keys });
    const b = await connect(second.url, name, await signToken(keys, { sub: ws.ownerId }));
    expect(b.outcome).toBe("synced");
    expect(text(b.doc)).toContain("survives restart");
    b.provider.destroy();
    await second.stop();
  });

  it("surfaces persistence failures (logged, reported, not swallowed)", async () => {
    let failing = true;
    const h = await startHarness({
      keys,
      wrapStore: (inner) => ({
        load: (n) => inner.load(n),
        store: (n, u) =>
          failing ? Promise.reject(new Error("boom: secret-detail")) : inner.store(n, u),
      }),
    });
    const page = await seed.createPage(ws);
    const name = docName(ws.workspaceId, page);
    const r = await connect(h.url, name, await signToken(keys, { sub: ws.ownerId }));
    write(r.doc, "unsaved");
    await waitFor(() => h.errors.length > 0);

    expect(h.errors[0]?.context).toEqual({ operation: "store", documentName: name });
    const line = h.logs.find((l) => l.includes("document store failed"));
    expect(line).toBeDefined();
    expect(line).toContain(name);
    expect(line).toContain('"errorClass":"Error"');
    expect(line).not.toContain("secret-detail");
    expect(line).not.toContain("unsaved");
    expect((await seed.readDocument(page)).version).toBe(0);

    // The document stays in memory and is retried on shutdown once the store recovers.
    failing = false;
    r.provider.destroy();
    await h.stop();
    expect((await seed.readDocument(page)).version).toBeGreaterThanOrEqual(1);
  });
});
