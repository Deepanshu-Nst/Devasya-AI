import * as Y from "yjs";

/**
 * Persistence boundary for collaborative documents.
 *
 * Yjs state MUST be persisted as native binary: store the result of
 * `Y.encodeStateAsUpdate(doc)` and restore it with `Y.applyUpdate(doc, bytes)`.
 * It must NEVER be reconstructed from JSON, HTML or Markdown, because that
 * loses CRDT history and breaks merging with concurrent clients.
 */
export interface DocumentStore {
  /** Returns the stored Yjs update, or null if the document does not exist. */
  load(documentName: string): Promise<Uint8Array | null>;
  /** Persists the full Yjs state update for the document. */
  store(documentName: string, update: Uint8Array): Promise<void>;
}

export class PersistenceNotConfiguredError extends Error {
  constructor() {
    super("Document persistence is not configured (planned for M2). Refusing to load or store.");
    this.name = "PersistenceNotConfiguredError";
  }
}

/** M1 placeholder: throws on every call. There is deliberately no in-memory fake. */
export class NotConfiguredDocumentStore implements DocumentStore {
  load(): Promise<Uint8Array | null> {
    return Promise.reject(new PersistenceNotConfiguredError());
  }
  store(): Promise<void> {
    return Promise.reject(new PersistenceNotConfiguredError());
  }
}

/** Serializes a live document to its native binary form. */
export function encodeDocument(doc: Y.Doc): Uint8Array {
  return Y.encodeStateAsUpdate(doc);
}

/** Applies a stored native binary update to a document. */
export function applyStoredUpdate(doc: Y.Doc, update: Uint8Array): void {
  Y.applyUpdate(doc, update);
}
