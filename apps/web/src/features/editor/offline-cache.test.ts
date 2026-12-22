import "fake-indexeddb/auto";
import { beforeEach, describe, expect, it } from "vitest";
import {
  clearOfflineDocuments,
  clearOfflineDocumentsExcept,
  offlineDbName,
  registerOfflineDb,
} from "./offline-cache";

function createDb(name: string): Promise<void> {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(name, 1);
    req.onsuccess = () => {
      req.result.close();
      resolve();
    };
    req.onerror = () => reject(req.error);
  });
}

async function names(): Promise<string[]> {
  return (await indexedDB.databases()).map((d) => d.name ?? "").sort();
}

describe("offline cache", () => {
  beforeEach(async () => {
    window.localStorage.clear();
    for (const n of await names()) indexedDB.deleteDatabase(n);
  });

  it("names databases per user, workspace and page", () => {
    expect(offlineDbName("u", "w", "p")).toBe("devasya-doc:u:w:p");
    expect(() => offlineDbName("u:x", "w", "p")).toThrow();
    expect(() => offlineDbName("", "w", "p")).toThrow();
  });

  it("clears every devasya-doc database and leaves others alone", async () => {
    await createDb(offlineDbName("u1", "w", "p1"));
    await createDb(offlineDbName("u2", "w", "p2"));
    await createDb("unrelated");
    registerOfflineDb(offlineDbName("u1", "w", "p1"));
    await clearOfflineDocuments();
    expect(await names()).toEqual(["unrelated"]);
    expect(window.localStorage.getItem("devasya-doc-registry")).toBeNull();
  });

  it("keeps the given user's caches with clearOfflineDocumentsExcept", async () => {
    await createDb(offlineDbName("u1", "w", "p1"));
    await createDb(offlineDbName("u2", "w", "p2"));
    await clearOfflineDocumentsExcept("u1");
    expect(await names()).toEqual(["devasya-doc:u1:w:p1"]);
  });

  it("stores only database names in the registry", () => {
    registerOfflineDb("devasya-doc:u:w:p");
    registerOfflineDb("devasya-doc:u:w:p");
    expect(window.localStorage.getItem("devasya-doc-registry")).toBe('["devasya-doc:u:w:p"]');
  });
});
