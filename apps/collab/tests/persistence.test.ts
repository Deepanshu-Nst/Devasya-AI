import * as Y from "yjs";
import { describe, expect, it } from "vitest";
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
    await expect(store().load("workspace:a:page:b")).rejects.toThrow(PersistenceNotConfiguredError);
  });

  it("throws on store", async () => {
    await expect(store().store("workspace:a:page:b", new Uint8Array())).rejects.toThrow(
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
