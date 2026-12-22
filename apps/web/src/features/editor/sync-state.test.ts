import { describe, expect, it } from "vitest";
import {
  INITIAL_SYNC_SNAPSHOT,
  deriveSyncState,
  isEditable,
  reduceSyncSnapshot,
  type SyncEvent,
  type SyncSnapshot,
} from "./sync-state";

const run = (events: SyncEvent[], start: SyncSnapshot = INITIAL_SYNC_SNAPSHOT): SyncSnapshot =>
  events.reduce(reduceSyncSnapshot, start);

const connectedEvents: SyncEvent[] = [
  { type: "status", status: "connected" },
  { type: "authenticated" },
  { type: "synced", state: true },
];

describe("sync state machine", () => {
  it("starts as connecting", () => {
    expect(deriveSyncState(INITIAL_SYNC_SNAPSHOT)).toBe("connecting");
  });

  it("is connected until the first sync, then synced", () => {
    const authed = run(connectedEvents.slice(0, 2));
    expect(deriveSyncState(authed)).toBe("connected");
    expect(deriveSyncState(run(connectedEvents))).toBe("synced");
  });

  it("shows saving while changes are unsynced", () => {
    const s = run([...connectedEvents, { type: "unsynced", count: 2 }]);
    expect(deriveSyncState(s)).toBe("saving");
    expect(deriveSyncState(run([{ type: "unsynced", count: 0 }], s))).toBe("synced");
  });

  it("reconnects after a clean disconnect", () => {
    const s = run([...connectedEvents, { type: "status", status: "disconnected" }]);
    expect(deriveSyncState(s)).toBe("reconnecting");
    expect(deriveSyncState(run([{ type: "status", status: "connecting" }], s))).toBe(
      "reconnecting",
    );
  });

  it("is offline when disconnected with local changes or when the browser is offline", () => {
    const dirty = run([
      ...connectedEvents,
      { type: "unsynced", count: 1 },
      { type: "status", status: "disconnected" },
    ]);
    expect(deriveSyncState(dirty)).toBe("offline");
    expect(deriveSyncState(run([{ type: "online", online: false }], run(connectedEvents)))).toBe(
      "offline",
    );
  });

  it("returns to synced after recovery", () => {
    const s = run([
      ...connectedEvents,
      { type: "online", online: false },
      { type: "status", status: "disconnected" },
      { type: "online", online: true },
      { type: "status", status: "connected" },
      { type: "authenticated" },
      { type: "unsynced", count: 0 },
    ]);
    expect(deriveSyncState(s)).toBe("synced");
  });

  it("errors on authentication failure and permission-denied close", () => {
    expect(deriveSyncState(run([{ type: "authenticationFailed" }]))).toBe("error");
    expect(deriveSyncState(run([{ type: "close", reason: "permission-denied" }]))).toBe("error");
    expect(deriveSyncState(run([{ type: "close", reason: "going away" }]))).toBe("connecting");
  });

  it("gates editing on sync, role and errors", () => {
    const synced = run(connectedEvents);
    expect(isEditable({ canEdit: true, snapshot: INITIAL_SYNC_SNAPSHOT })).toBe(false);
    expect(isEditable({ canEdit: true, snapshot: run(connectedEvents.slice(0, 2)) })).toBe(false);
    expect(isEditable({ canEdit: true, snapshot: synced })).toBe(true);
    expect(isEditable({ canEdit: false, snapshot: synced })).toBe(false);
    expect(
      isEditable({ canEdit: true, snapshot: run([{ type: "authenticationFailed" }], synced) }),
    ).toBe(false);
  });

  it("keeps editing open through a disconnect", () => {
    const s = run([...connectedEvents, { type: "status", status: "disconnected" }]);
    expect(isEditable({ canEdit: true, snapshot: s })).toBe(true);
  });
});

describe("read-only scope", () => {
  it("blocks editing when the server authenticates a readonly scope, and restores on read-write", () => {
    const rw = run(connectedEvents);
    expect(isEditable({ canEdit: true, snapshot: rw })).toBe(true);
    const ro = run([{ type: "authenticated", scope: "readonly" }], rw);
    expect(ro.readOnly).toBe(true);
    expect(isEditable({ canEdit: true, snapshot: ro })).toBe(false);
    const back = run([{ type: "authenticated", scope: "read-write" }], ro);
    expect(isEditable({ canEdit: true, snapshot: back })).toBe(true);
  });
});
