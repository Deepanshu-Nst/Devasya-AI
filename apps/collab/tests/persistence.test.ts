import * as Y from "yjs";
import { describe, expect, it } from "vitest";
import { withTransaction, type Connectable } from "../src/db.js";
import {
  type DocumentStore,
  NotConfiguredDocumentStore,
  PersistenceNotConfiguredError,
  applyStoredUpdate,
  encodeDocument,
} from "../src/persistence.js";

const store = (): DocumentStore => new NotConfiguredDocumentStore();

describe("NotConfiguredDocumentStore", () => {
  it("throws on load", async () => {
    await expect(store().load("x")).rejects.toThrow(PersistenceNotConfiguredError);
  });

  it("throws on store", async () => {
    await expect(store().store("x", new Uint8Array())).rejects.toThrow(
      PersistenceNotConfiguredError,
    );
  });
});

describe("native binary encoding", () => {
  it("round-trips a Y.Doc through Y.encodeStateAsUpdate / Y.applyUpdate", () => {
    const a = new Y.Doc();
    a.getText("t").insert(0, "hello");
    const b = new Y.Doc();
    applyStoredUpdate(b, encodeDocument(a));
    expect(b.getText("t").toJSON()).toBe("hello");
  });
});

describe("withTransaction", () => {
  const fake = (failOn?: string) => {
    const calls: string[] = [];
    let released: boolean | undefined;
    const client = {
      query: (text: string) => {
        calls.push(text);
        if (failOn !== undefined && text === failOn) return Promise.reject(new Error("db down"));
        return Promise.resolve({ rows: [] });
      },
      release: (destroy?: boolean) => {
        released = destroy ?? false;
      },
    };
    return {
      db: { connect: () => Promise.resolve(client) } as unknown as Connectable,
      calls,
      released: () => released,
    };
  };

  it("commits and releases the connection", async () => {
    const f = fake();
    await expect(withTransaction(f.db, () => Promise.resolve(7))).resolves.toBe(7);
    expect(f.calls).toEqual(["BEGIN", "COMMIT"]);
    expect(f.released()).toBe(false);
  });

  it("rolls back, rethrows and releases when the callback fails", async () => {
    const f = fake();
    await expect(withTransaction(f.db, () => Promise.reject(new Error("boom")))).rejects.toThrow(
      "boom",
    );
    expect(f.calls).toEqual(["BEGIN", "ROLLBACK"]);
    expect(f.released()).toBe(false);
  });

  it("discards the connection when the rollback itself fails", async () => {
    const f = fake("ROLLBACK");
    await expect(withTransaction(f.db, () => Promise.reject(new Error("boom")))).rejects.toThrow(
      "boom",
    );
    expect(f.released()).toBe(true);
  });
});
