import { randomUUID } from "node:crypto";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  AccessControl,
  AccessListener,
  AccessRechecker,
  SessionRegistry,
  parseAccessEvent,
  type ListenerClient,
  type Session,
} from "../src/access/index.js";
import type { LiveConnection, SessionInit } from "../src/access/types.js";
import type { Queryable } from "../src/db.js";
import { createLogger } from "../src/logger.js";

const logs: string[] = [];
const logger = createLogger("debug", (l) => logs.push(l));
const sleep = (ms: number): Promise<void> => new Promise((r) => setTimeout(r, ms));

interface FakeConn extends LiveConnection {
  closes: number;
  socketCloses: number;
}
function fakeConn(): FakeConn {
  const c: FakeConn = {
    closes: 0,
    socketCloses: 0,
    close: () => {
      c.closes += 1;
    },
    webSocket: {
      close: () => {
        c.socketCloses += 1;
      },
    },
  };
  return c;
}

function init(over: Partial<Session> = {}): Session {
  return {
    socketId: randomUUID(),
    documentName: "d",
    userId: randomUUID(),
    workspaceId: randomUUID(),
    pageId: randomUUID(),
    role: "editor",
    expiresAtMs: Date.now() + 60_000,
    verifiedAtMs: Date.now(),
    connection: fakeConn(),
    closed: false,
    ...over,
  };
}

const add = (r: SessionRegistry, over: Partial<Session> = {}): Session => {
  const rest: Partial<Session> = init(over);
  delete rest.closed;
  return r.register(rest as SessionInit);
};

afterEach(() => {
  logs.length = 0;
});

describe("parseAccessEvent", () => {
  const ws = randomUUID();
  const id = randomUUID();
  it("parses membership and page events", () => {
    expect(
      parseAccessEvent(
        JSON.stringify({ type: "membership", op: "delete", workspace_id: ws, user_id: id }),
      ),
    ).toEqual({ type: "membership", op: "delete", workspaceId: ws, userId: id });
    expect(
      parseAccessEvent(
        JSON.stringify({ type: "page", op: "archived", workspace_id: ws, page_id: id }),
      ),
    ).toEqual({ type: "page", op: "archived", workspaceId: ws, pageId: id });
  });
  it.each([
    undefined,
    "",
    "not json",
    "{}",
    JSON.stringify({ type: "membership", op: "insert", workspace_id: ws, user_id: id }),
    JSON.stringify({ type: "membership", op: "update", workspace_id: "x", user_id: id }),
    JSON.stringify({ type: "page", op: "deleted", workspace_id: ws, page_id: id }),
  ])("rejects %j", (payload) => {
    expect(parseAccessEvent(payload)).toBeNull();
  });
});

describe("SessionRegistry", () => {
  it("closes a session when its lease ends, once, and clears its timer", async () => {
    const r = new SessionRegistry({ logger });
    const s = add(r, { expiresAtMs: Date.now() + 60 });
    expect(r.size).toBe(1);
    await sleep(150);
    const conn = s.connection as FakeConn;
    expect(conn.closes).toBe(1);
    expect(conn.socketCloses).toBe(1);
    expect(r.size).toBe(0);
    expect(r.closedTotals()).toEqual({ token_expired: 1 });
    expect(r.isRevoked(conn)).toBe(true);
  });

  it("closes immediately when the lease is already over", () => {
    const r = new SessionRegistry({ logger });
    const s = add(r, { expiresAtMs: Date.now() - 1 });
    expect(s.closed).toBe(true);
    expect(r.size).toBe(0);
  });

  it("closes every session of a member in one workspace, and nobody else", () => {
    const r = new SessionRegistry({ logger });
    const ws = randomUUID();
    const user = randomUUID();
    const a = add(r, { workspaceId: ws, userId: user });
    const b = add(r, { workspaceId: ws, userId: user });
    const otherUser = add(r, { workspaceId: ws });
    const otherWs = add(r, { userId: user });
    expect(r.closeMember(ws, user, "membership_removed")).toBe(2);
    expect([a.closed, b.closed, otherUser.closed, otherWs.closed]).toEqual([
      true,
      true,
      false,
      false,
    ]);
    // Repeated notifications are no-ops.
    expect(r.closeMember(ws, user, "membership_removed")).toBe(0);
    expect((a.connection as FakeConn).closes).toBe(1);
    expect(r.size).toBe(2);
  });

  it("closes every connection to a page", () => {
    const r = new SessionRegistry({ logger });
    const page = randomUUID();
    const a = add(r, { pageId: page });
    const b = add(r, { pageId: page });
    const c = add(r);
    expect(r.closePage(page, "page_archived")).toBe(2);
    expect(a.closed && b.closed).toBe(true);
    expect(c.closed).toBe(false);
  });

  it("unregister removes the session and its timer; dispose empties everything", () => {
    const r = new SessionRegistry({ logger });
    const s = add(r);
    r.unregister(s.socketId, s.documentName);
    expect(r.size).toBe(0);
    expect(s.closed).toBe(false);
    add(r);
    add(r);
    r.dispose();
    expect(r.size).toBe(0);
  });

  it("a failing close does not stop the others", () => {
    const r = new SessionRegistry({ logger });
    const ws = randomUUID();
    const user = randomUUID();
    const bad = fakeConn();
    bad.close = () => {
      throw new Error("boom");
    };
    add(r, { workspaceId: ws, userId: user, connection: bad });
    const good = add(r, { workspaceId: ws, userId: user });
    expect(r.closeMember(ws, user, "role_changed")).toBe(2);
    expect((good.connection as FakeConn).closes).toBe(1);
  });

  it("closeConnection revokes a connection that is not registered yet", () => {
    const r = new SessionRegistry({ logger });
    const c = fakeConn();
    r.closeConnection(c, "token_expired");
    r.closeConnection(c, "token_expired");
    expect(c.closes).toBe(1);
    expect(r.isRevoked(c)).toBe(true);
  });
});

describe("AccessRechecker", () => {
  interface Row {
    page_id: string;
    user_id: string;
    page_workspace_id: string | null;
    archived: boolean | null;
    role: string | null;
  }
  function fakeDb(answer: (s: Session) => Partial<Row> | null): {
    db: Queryable;
    calls: unknown[][];
    fail: { value: boolean };
  } {
    const calls: unknown[][] = [];
    const fail = { value: false };
    const sessions: Session[] = [];
    const db: Queryable = {
      query: ((_sql: string, values?: unknown[]) => {
        calls.push(values ?? []);
        if (fail.value) return Promise.reject(new Error("db down: secret"));
        const [pages, users] = values as [string[], string[]];
        const rows = pages.flatMap((p, i): Row[] => {
          const s = sessions.find((x) => x.pageId === p && x.userId === users[i]);
          if (s === undefined) return [];
          const a = answer(s);
          if (a === null) {
            return [
              {
                page_id: p,
                user_id: users[i] ?? "",
                page_workspace_id: null,
                archived: null,
                role: null,
              },
            ];
          }
          return [
            {
              page_id: p,
              user_id: users[i] ?? "",
              page_workspace_id: s.workspaceId,
              archived: false,
              role: s.role,
              ...a,
            },
          ];
        });
        return Promise.resolve({ rows });
      }) as Queryable["query"],
    };
    return Object.assign({ db, calls, fail }, { sessions });
  }

  function setup(answer: (s: Session) => Partial<Row> | null, maxStalenessMs = 60_000) {
    const registry = new SessionRegistry({ logger });
    const f = fakeDb(answer) as ReturnType<typeof fakeDb> & { sessions: Session[] };
    const clock = { t: Date.now() };
    const rechecker = new AccessRechecker({
      db: f.db,
      registry,
      logger,
      maxStalenessMs,
      now: () => clock.t,
    });
    const make = (over: Partial<Session> = {}): Session => {
      const s = add(registry, { verifiedAtMs: clock.t, ...over });
      f.sessions.push(s);
      return s;
    };
    return { registry, rechecker, make, clock, ...f };
  }

  it("verifies many sessions with one batched query", async () => {
    const t = setup(() => ({}));
    const sessions = Array.from({ length: 25 }, () => t.make());
    t.clock.t += 1000;
    await t.rechecker.sweep();
    expect(t.calls).toHaveLength(1);
    expect(t.calls[0]?.[0]).toHaveLength(25);
    expect(sessions.every((s) => !s.closed && s.verifiedAtMs === t.clock.t)).toBe(true);
  });

  it("deduplicates identical (page, user) pairs", async () => {
    const t = setup(() => ({}));
    const page = randomUUID();
    const user = randomUUID();
    const ws = randomUUID();
    t.make({ pageId: page, userId: user, workspaceId: ws });
    t.make({ pageId: page, userId: user, workspaceId: ws });
    await t.rechecker.sweep();
    expect(t.calls[0]?.[0]).toHaveLength(1);
  });

  it.each([
    ["role changed", { role: "viewer" }, "role_changed"],
    ["membership gone", { role: null }, "membership_removed"],
    ["page archived", { archived: true }, "page_archived"],
    ["page in another workspace", { page_workspace_id: randomUUID() }, "page_unavailable"],
  ] as const)("closes on %s", async (_n, answer, category) => {
    const t = setup(() => answer);
    const s = t.make();
    await t.rechecker.sweep();
    expect(s.closed).toBe(true);
    expect(t.registry.closedTotals()[category]).toBe(1);
  });

  it("closes when the page no longer exists", async () => {
    const t = setup(() => null);
    const s = t.make();
    await t.rechecker.sweep();
    expect(s.closed).toBe(true);
  });

  it("fails closed only after the staleness window while the database is down", async () => {
    const t = setup(() => ({}), 60_000);
    const s = t.make();
    t.fail.value = true;
    t.clock.t += 30_000;
    await t.rechecker.sweep();
    expect(s.closed).toBe(false);
    t.clock.t += 31_000;
    await t.rechecker.sweep();
    expect(s.closed).toBe(true);
    expect(t.registry.closedTotals()).toEqual({ authz_stale: 1 });
    expect(logs.join("\n")).not.toContain("secret");
  });

  it("a successful check refreshes the staleness clock", async () => {
    const t = setup(() => ({}), 60_000);
    const s = t.make();
    t.clock.t += 50_000;
    await t.rechecker.sweep();
    t.fail.value = true;
    t.clock.t += 50_000;
    await t.rechecker.sweep();
    expect(s.closed).toBe(false);
  });

  it("a check that never answers counts as failed (timeout) and stale sessions close", async () => {
    const registry = new SessionRegistry({ logger });
    const clock = { t: Date.now() };
    const rechecker = new AccessRechecker({
      db: { query: () => new Promise(() => undefined) },
      registry,
      logger,
      maxStalenessMs: 1000,
      checkTimeoutMs: 30,
      now: () => clock.t,
    });
    const s = add(registry, { verifiedAtMs: clock.t - 5000 });
    await rechecker.sweep();
    expect(s.closed).toBe(true);
  });

  it("concurrent sweeps coalesce", async () => {
    const t = setup(() => ({}));
    t.make();
    await Promise.all([t.rechecker.sweep(), t.rechecker.sweep(), t.rechecker.sweep()]);
    expect(t.calls.length).toBeLessThanOrEqual(2);
  });
});

class FakeClient implements ListenerClient {
  static instances: FakeClient[] = [];
  static failConnect = 0;
  listening = false;
  ended = false;
  private notify: ((c: string, p: string | undefined) => void) | null = null;
  private error: ((e: unknown) => void) | null = null;
  private end_: (() => void) | null = null;
  constructor() {
    FakeClient.instances.push(this);
  }
  connect(): Promise<void> {
    if (FakeClient.failConnect > 0) {
      FakeClient.failConnect -= 1;
      return Promise.reject(new Error("refused: postgres://u:pw@host"));
    }
    return Promise.resolve();
  }
  listen(): Promise<void> {
    this.listening = true;
    return Promise.resolve();
  }
  onNotification(cb: (c: string, p: string | undefined) => void): void {
    this.notify = cb;
  }
  onError(cb: (e: unknown) => void): void {
    this.error = cb;
  }
  onEnd(cb: () => void): void {
    this.end_ = cb;
  }
  end(): Promise<void> {
    this.ended = true;
    return Promise.resolve();
  }
  backendPid(): Promise<number> {
    return Promise.resolve(1);
  }
  send(channel: string, payload?: string): void {
    this.notify?.(channel, payload);
  }
  drop(): void {
    this.end_?.();
  }
  breakWithError(): void {
    this.error?.(new Error("terminating connection"));
  }
}

const until = async (p: () => boolean, ms = 3000): Promise<void> => {
  const start = Date.now();
  while (!p()) {
    if (Date.now() - start > ms) throw new Error("until timeout");
    await sleep(5);
  }
};

describe("AccessListener", () => {
  afterEach(() => {
    FakeClient.instances = [];
    FakeClient.failConnect = 0;
  });

  it("listens, then reconnects after a drop and re-announces readiness each time", async () => {
    const onListening = vi.fn();
    const events: unknown[] = [];
    const l = new AccessListener({
      factory: () => new FakeClient(),
      logger,
      onEvent: (e) => events.push(e),
      onListening,
      baseDelayMs: 5,
      maxDelayMs: 20,
    });
    l.start();
    await until(() => l.status().state === "listening");
    expect(onListening).toHaveBeenCalledTimes(1);
    const first = FakeClient.instances[0];
    expect(first?.listening).toBe(true);

    first?.send("devasya_access", "garbage");
    first?.send("other_channel", "{}");
    expect(events).toEqual([null]);

    first?.drop();
    expect(l.status().state).toBe("backoff");
    await until(() => l.status().state === "listening");
    expect(onListening).toHaveBeenCalledTimes(2);
    expect(first?.ended).toBe(true);
    expect(l.status()).toMatchObject({ connects: 2, failures: 1 });

    // The old client's late events are ignored.
    first?.send("devasya_access", "late");
    first?.breakWithError();
    expect(events).toEqual([null]);
    expect(l.status().state).toBe("listening");
    await l.stop();
    expect(FakeClient.instances[1]?.ended).toBe(true);
    expect(l.status().state).toBe("stopped");
  });

  it("backs off exponentially with a cap and jitter, and never logs the error text", async () => {
    FakeClient.failConnect = 4;
    const l = new AccessListener({
      factory: () => new FakeClient(),
      logger,
      onEvent: () => undefined,
      onListening: () => undefined,
      baseDelayMs: 4,
      maxDelayMs: 16,
      random: () => 1,
    });
    l.start();
    await until(() => l.status().state === "listening");
    const delays = logs
      .map((x) => JSON.parse(x) as { retryInMs?: number })
      .filter((x) => x.retryInMs !== undefined)
      .map((x) => x.retryInMs);
    expect(delays).toEqual([4, 8, 16, 16]);
    expect(logs.join("\n")).not.toContain("pw@host");
    await l.stop();
  });

  it("jitter never drops below half the ceiling", async () => {
    FakeClient.failConnect = 1;
    const l = new AccessListener({
      factory: () => new FakeClient(),
      logger,
      onEvent: () => undefined,
      onListening: () => undefined,
      baseDelayMs: 40,
      random: () => 0,
    });
    l.start();
    await until(() => l.status().state === "backoff");
    const d = logs
      .map((x) => JSON.parse(x) as { retryInMs?: number })
      .find((x) => x.retryInMs !== undefined);
    expect(d?.retryInMs).toBe(20);
    await l.stop();
  });

  it("stop() during backoff cancels the retry", async () => {
    FakeClient.failConnect = 1;
    const l = new AccessListener({
      factory: () => new FakeClient(),
      logger,
      onEvent: () => undefined,
      onListening: () => undefined,
      baseDelayMs: 30,
    });
    l.start();
    await until(() => l.status().state === "backoff");
    await l.stop();
    await sleep(80);
    expect(FakeClient.instances).toHaveLength(1);
  });
});

describe("AccessControl with a fake listener transport", () => {
  afterEach(() => {
    FakeClient.instances = [];
  });

  it("re-authorises every live connection after the listener reconnects", async () => {
    let revoked = false;
    const sessions: Session[] = [];
    const db: Queryable = {
      query: ((_s: string, v?: unknown[]) => {
        const [pages, users] = v as [string[], string[]];
        return Promise.resolve({
          rows: pages.map((p, i) => {
            const s = sessions.find((x) => x.pageId === p && x.userId === users[i]);
            return {
              page_id: p,
              user_id: users[i],
              page_workspace_id: s?.workspaceId ?? null,
              archived: false,
              role: revoked ? null : (s?.role ?? null),
            };
          }),
        });
      }) as Queryable["query"],
    };
    const access = new AccessControl({
      logger,
      db,
      recheckMs: 60_000,
      maxStalenessMs: 120_000,
      listenerFactory: () => new FakeClient(),
      listenerBaseDelayMs: 5,
      listenerMaxDelayMs: 10,
    });
    access.start();
    await until(() => access.status().listener.state === "listening");
    const a = add(access.registry);
    const b = add(access.registry);
    sessions.push(a, b);

    // Membership removed while the listener is down: the notification is lost.
    FakeClient.instances[0]?.drop();
    revoked = true;
    expect(access.status().listener.state).toBe("backoff");
    await until(() => a.closed && b.closed);
    expect(access.status().closed).toEqual({ membership_removed: 2 });
    expect(access.status().listener.connects).toBe(2);
    await access.stop();
    expect(access.registry.size).toBe(0);
  });

  it("closes on a notification and treats a malformed one as 'check everything'", async () => {
    const access = new AccessControl({
      logger,
      db: { query: (() => Promise.resolve({ rows: [] })) as unknown as Queryable["query"] },
      recheckMs: 60_000,
      maxStalenessMs: 120_000,
      listenerFactory: () => new FakeClient(),
    });
    access.start();
    await until(() => access.status().listener.state === "listening");
    const ws = randomUUID();
    const user = randomUUID();
    const page = randomUUID();
    const a = add(access.registry, { workspaceId: ws, userId: user });
    const b = add(access.registry, { pageId: page });
    const c = add(access.registry);
    const client = FakeClient.instances[0];
    client?.send(
      "devasya_access",
      JSON.stringify({ type: "membership", op: "update", workspace_id: ws, user_id: user }),
    );
    client?.send(
      "devasya_access",
      JSON.stringify({ type: "page", op: "archived", workspace_id: ws, page_id: page }),
    );
    expect([a.closed, b.closed, c.closed]).toEqual([true, true, false]);
    // Malformed -> sweep; the fake db returns no rows, so the page is gone.
    client?.send("devasya_access", "???");
    await until(() => c.closed);
    expect(access.status().closed).toEqual({
      role_changed: 1,
      page_archived: 1,
      page_unavailable: 1,
    });
    await access.stop();
  });

  it("guardMessage rejects after expiry, after revocation and without a lease", () => {
    const access = new AccessControl({ logger, db: null, recheckMs: 1000, maxStalenessMs: 2000 });
    const conn = fakeConn();
    expect(() => {
      access.guardMessage(conn, { expiresAtMs: Date.now() + 10_000 });
    }).not.toThrow();
    expect(() => {
      access.guardMessage(conn, { expiresAtMs: Date.now() - 1 });
    }).toThrow();
    expect(conn.closes).toBe(1);
    expect(() => {
      access.guardMessage(conn, { expiresAtMs: Date.now() + 10_000 });
    }).toThrow();
    expect(() => {
      access.guardMessage(fakeConn(), {});
    }).toThrow();
    expect(access.status().listener.state).toBe("disabled");
  });
});
