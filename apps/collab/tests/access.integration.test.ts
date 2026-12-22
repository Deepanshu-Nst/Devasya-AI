import * as Y from "yjs";
import { afterAll, afterEach, beforeAll, describe, expect, it } from "vitest";
import type { Queryable } from "../src/db.js";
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
const sleep = (ms: number): Promise<void> => new Promise((r) => setTimeout(r, ms));
const liveText = (h: Harness, name: string): string =>
  h.server.hocuspocus.documents.get(name)?.getXmlFragment(FRAGMENT).toJSON() ?? "";

describe("live authorization (real Postgres, real triggers)", () => {
  const seed = new Seeder();
  let keys: TestKeys;
  const opened: ConnectResult[] = [];
  const harnesses: Harness[] = [];

  const token = (sub: string, expiresInSeconds?: number): Promise<string> =>
    signToken(keys, { sub, ...(expiresInSeconds === undefined ? {} : { expiresInSeconds }) });
  const start = async (
    config = testConfig(),
    extra: Partial<Parameters<typeof startHarness>[0]> = {},
  ): Promise<Harness> => {
    const h = await startHarness({ keys, config, ...extra });
    harnesses.push(h);
    return h;
  };
  const open = async (h: Harness, name: string, tok: string): Promise<ConnectResult> => {
    const r = await connect(h.url, name, tok);
    opened.push(r);
    return r;
  };
  const listening = (h: Harness): Promise<void> =>
    waitFor(() => h.access.status().listener.state === "listening");
  const closed = (h: Harness, key: string): number =>
    (h.access.status().closed as Record<string, number | undefined>)[key] ?? 0;

  beforeAll(async () => {
    keys = await createTestKeys();
  });
  afterEach(async () => {
    for (const r of opened.splice(0)) r.provider.destroy();
    for (const h of harnesses.splice(0)) await h.stop();
  });
  afterAll(async () => {
    await seed.close();
  });

  async function fixture(): Promise<{
    ws: SeededWorkspace;
    editor: string;
    viewer: string;
    page: string;
    name: string;
  }> {
    const ws = await seed.createWorkspace();
    const editor = await seed.addMember(ws, "editor");
    const viewer = await seed.addMember(ws, "viewer");
    const page = await seed.createPage(ws);
    return { ws, editor, viewer, page, name: docName(ws.workspaceId, page) };
  }

  it("A: closes the connection when the token expires and applies nothing afterwards", async () => {
    const f = await fixture();
    const h = await start();
    const r = await open(h, f.name, await token(f.editor, 2));
    expect(r.outcome).toBe("synced");
    write(r.doc, "before-expiry ");
    await waitFor(() => liveText(h, f.name).includes("before-expiry"));
    expect(h.access.registry.size).toBe(1);

    await waitFor(() => closed(h, "token_expired") === 1, 6000);
    expect(h.access.registry.size).toBe(0);

    // The provider reconnects with the same, now expired, token: denied, nothing applied.
    write(r.doc, "after-expiry ");
    await sleep(500);
    expect(liveText(h, f.name)).not.toContain("after-expiry");
    const saved = await seed.readDocument(f.page);
    const restored = new Y.Doc();
    Y.applyUpdate(restored, saved.state ?? new Uint8Array());
    expect(text(restored)).toContain("before-expiry");
    expect(text(restored)).not.toContain("after-expiry");

    // A fresh token reconnects.
    const again = await open(h, f.name, await token(f.editor));
    expect(again.outcome).toBe("synced");
    expect(text(again.doc)).toContain("before-expiry");
  });

  it("rejects an already-expired lease at connect time", async () => {
    const f = await fixture();
    const h = await start();
    const r = await open(h, f.name, await token(f.editor, -3));
    expect(r.outcome).toBe("denied");
    expect(h.access.registry.size).toBe(0);
  });

  it("B: closes live connections when the membership is deleted; new connections are denied", async () => {
    const f = await fixture();
    const h = await start();
    await listening(h);
    const tok = await token(f.editor);
    const r = await open(h, f.name, tok);
    const other = await open(h, f.name, await token(f.ws.ownerId));
    expect(h.access.registry.size).toBe(2);

    await seed.removeMember(f.ws, f.editor);
    await waitFor(() => closed(h, "membership_removed") === 1);
    expect(h.access.registry.size).toBe(1);

    write(r.doc, "revoked-write ");
    await sleep(400);
    expect(liveText(h, f.name)).not.toContain("revoked-write");
    expect(text(other.doc)).not.toContain("revoked-write");
    expect((await open(h, f.name, tok)).outcome).toBe("denied");
  });

  it("C: editor -> viewer closes the old socket; reconnect is read-only and writes are dropped", async () => {
    const f = await fixture();
    const h = await start();
    await listening(h);
    const r = await open(h, f.name, await token(f.editor));
    expect(r.readOnly).toBe(false);
    write(r.doc, "as-editor ");
    await waitFor(async () => (await seed.readDocument(f.page)).version >= 1);
    const before = await seed.readDocument(f.page);

    await seed.changeRole(f.ws, f.editor, "viewer");
    await waitFor(() => closed(h, "role_changed") === 1);
    // The provider reconnects on its own (token still valid) and is re-authorised as viewer.
    await waitFor(() => h.access.registry.size === 1 && r.provider.authorizedScope === "readonly");
    const reconnected = await open(h, f.name, await token(f.editor));
    expect(reconnected.readOnly).toBe(true);

    write(r.doc, "as-viewer ");
    write(reconnected.doc, "as-viewer-2 ");
    await sleep(600);
    expect(liveText(h, f.name)).not.toContain("as-viewer");
    const after = await seed.readDocument(f.page);
    expect(after.version).toBe(before.version);
    expect(Buffer.from(after.state ?? []).equals(Buffer.from(before.state ?? []))).toBe(true);
  });

  it("viewer updates are neither applied nor persisted", async () => {
    const f = await fixture();
    const h = await start();
    const viewer = await open(h, f.name, await token(f.viewer));
    const editor = await open(h, f.name, await token(f.editor));
    expect(viewer.readOnly).toBe(true);
    write(viewer.doc, "viewer-text");
    await sleep(600);
    expect(text(editor.doc)).not.toContain("viewer-text");
    expect(liveText(h, f.name)).not.toContain("viewer-text");
    expect((await seed.readDocument(f.page)).version).toBe(0);
    write(editor.doc, "editor-text");
    await waitFor(async () => (await seed.readDocument(f.page)).version >= 1);
    const saved = new Y.Doc();
    Y.applyUpdate(saved, (await seed.readDocument(f.page)).state ?? new Uint8Array());
    expect(text(saved)).toContain("editor-text");
    expect(text(saved)).not.toContain("viewer-text");
  });

  it("closes every connection to an archived page and nobody else's", async () => {
    const f = await fixture();
    const other = await seed.createPage(f.ws);
    const h = await start();
    await listening(h);
    await open(h, f.name, await token(f.editor));
    await open(h, f.name, await token(f.viewer));
    const keep = await open(h, docName(f.ws.workspaceId, other), await token(f.editor));
    expect(h.access.registry.size).toBe(3);

    await seed.archivePage(f.ws, f.page);
    await waitFor(() => closed(h, "page_archived") === 2);
    await waitFor(() => h.access.registry.size === 1);
    expect(keep.provider.isAuthenticated).toBe(true);
    expect((await open(h, f.name, await token(f.editor))).outcome).toBe("denied");
  });

  it("closes all sessions of one user (several pages and tabs), none of another member", async () => {
    const f = await fixture();
    const page2 = await seed.createPage(f.ws);
    const name2 = docName(f.ws.workspaceId, page2);
    const h = await start();
    await listening(h);
    const tok = await token(f.editor);
    await open(h, f.name, tok);
    await open(h, f.name, tok);
    await open(h, name2, tok);
    await open(h, f.name, await token(f.viewer));
    expect(h.access.registry.size).toBe(4);

    await seed.removeMember(f.ws, f.editor);
    await waitFor(() => closed(h, "membership_removed") === 3);
    await waitFor(() => h.access.registry.size === 1);
    // The viewer is untouched.
    expect(h.access.registry.live()[0]?.userId).toBe(f.viewer);
  });

  it("empties the registry after clients disconnect and after destroy", async () => {
    const f = await fixture();
    const h = await start();
    const a = await open(h, f.name, await token(f.editor));
    const b = await open(h, f.name, await token(f.viewer));
    expect(h.access.registry.size).toBe(2);
    a.provider.destroy();
    await waitFor(() => h.access.registry.size === 1);
    b.provider.destroy();
    await waitFor(() => h.access.registry.size === 0);
    const c = await open(h, f.name, await token(f.editor));
    expect(c.outcome).toBe("synced");
    await h.stop();
    harnesses.splice(harnesses.indexOf(h), 1);
    expect(h.access.registry.size).toBe(0);
    expect(h.access.status().listener.state).toBe("stopped");
  });

  it("server restart: leases vanish and every reconnect re-runs full authentication", async () => {
    const f = await fixture();
    const first = await start();
    const tok = await token(f.editor);
    const r = await open(first, f.name, tok);
    expect(first.access.registry.size).toBe(1);
    r.provider.destroy();
    await first.stop();
    harnesses.splice(harnesses.indexOf(first), 1);
    expect(first.access.registry.size).toBe(0);

    // Revoked while the server was down: no state survives, so the reconnect is denied.
    await seed.removeMember(f.ws, f.editor);
    const second = await start();
    expect(second.access.registry.size).toBe(0);
    expect((await open(second, f.name, tok)).outcome).toBe("denied");
    // A member still gets in, with a fresh lease.
    const ok = await open(second, f.name, await token(f.viewer));
    expect(ok.outcome).toBe("synced");
    expect(second.access.registry.size).toBe(1);
  });

  it("D: listener connection terminated: reconnects and re-authorises changes made while down", async () => {
    const f = await fixture();
    const h = await start(testConfig(), { listenerBaseDelayMs: 400 });
    await listening(h);
    await open(h, f.name, await token(f.editor));
    const pid = await h.access.listener?.backendPid();
    expect(pid).toBeGreaterThan(0);
    const before = h.access.status().listener.connects;

    await h.pool.query("SELECT pg_terminate_backend($1)", [pid]);
    await waitFor(() => h.access.status().listener.state !== "listening");
    // Committed while nobody listens: the notification is lost.
    await seed.removeMember(f.ws, f.editor);

    await listening(h);
    expect(h.access.status().listener.connects).toBe(before + 1);
    await waitFor(() => closed(h, "membership_removed") === 1);
    expect(h.access.registry.size).toBe(0);
  });

  it("D: the periodic sweep closes revoked connections when no listener runs", async () => {
    const f = await fixture();
    const h = await start(
      testConfig({ COLLAB_AUTHZ_RECHECK_MS: "200", COLLAB_AUTHZ_MAX_STALENESS_MS: "5000" }),
      { noListener: true },
    );
    h.access.start();
    expect(h.access.status().listener.state).toBe("disabled");
    await open(h, f.name, await token(f.editor));
    await open(h, f.name, await token(f.viewer));
    await seed.changeRole(f.ws, f.viewer, "editor");
    await waitFor(() => closed(h, "role_changed") === 1);
    await seed.removeMember(f.ws, f.editor);
    await waitFor(() => closed(h, "membership_removed") === 1);
    expect(h.access.registry.size).toBe(0);
  });

  it("D: fails closed when the database is unreachable for longer than the staleness window", async () => {
    const f = await fixture();
    const outage = { value: false };
    const h = await start(
      testConfig({ COLLAB_AUTHZ_RECHECK_MS: "150", COLLAB_AUTHZ_MAX_STALENESS_MS: "900" }),
      {
        noListener: true,
        accessDb: (pool): Queryable => ({
          query: (sql, values) =>
            outage.value
              ? Promise.reject(new Error("connection refused"))
              : pool.query(sql, values),
        }),
      },
    );
    const r = await open(h, f.name, await token(f.editor));
    await sleep(500);
    expect(h.access.registry.size).toBe(1);

    outage.value = true;
    await sleep(300);
    expect(h.access.registry.size).toBe(1);
    await waitFor(() => closed(h, "authz_stale") === 1, 4000);
    expect(h.access.registry.size).toBe(0);
    expect(h.access.status().sweep.lastFailureAt).not.toBeNull();
    write(r.doc, "during-outage");
    await sleep(300);
    expect(liveText(h, f.name)).not.toContain("during-outage");
  });

  it("E: /ready reports listener state without secrets, and logs carry no secrets", async () => {
    const h = await start();
    await listening(h);
    const base = h.url.replace("ws://", "http://");
    const res = await fetch(`${base}/ready`);
    const raw = await res.text();
    const body = JSON.parse(raw) as { status: string; access: { listener: { state: string } } };
    expect(body.status).toBe("ready");
    expect(body.access.listener.state).toBe("listening");
    expect(raw).not.toMatch(/postgres|password|devasya_collab/i);
    expect(h.logs.join("\n")).not.toMatch(/devasya_collab_dev_password/);
  });

  it("a user in another workspace is not affected by a revocation elsewhere", async () => {
    const a = await fixture();
    const b = await fixture();
    const h = await start();
    await listening(h);
    const mine = await open(h, a.name, await token(a.editor));
    await open(h, b.name, await token(b.editor));
    await seed.removeMember(b.ws, b.editor);
    await waitFor(() => closed(h, "membership_removed") === 1);
    await sleep(200);
    expect(mine.provider.isAuthenticated).toBe(true);
    expect(h.access.registry.size).toBe(1);
  });
});
