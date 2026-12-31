import * as Y from "yjs";
import { withTransaction, type Connectable, type Queryable } from "./db.js";
import { parseDocumentName } from "./document-name.js";
import { createLogger, type Logger } from "./logger.js";
import { createLogOnlyReporter, type ErrorReporter } from "./observability.js";
import { applyProjection, type ProjectionDeps } from "./projection/apply.js";

/**
 * Persistence boundary for collaborative documents.
 *
 * Yjs state MUST be persisted as native binary: store the result of
 * `Y.encodeStateAsUpdate(doc)` and restore it with `Y.applyUpdate(doc, bytes)`.
 * It must NEVER be reconstructed from JSON, HTML or Markdown, because that
 * loses CRDT history and breaks merging with concurrent clients.
 *
 * Implementations depend only on the verified document name, never on a connection.
 */
export interface DocumentStore {
  /** Returns the stored Yjs update, or null for a new empty document. Throws if the document row does not exist. */
  load(documentName: string): Promise<Uint8Array | null>;
  /** Persists the full Yjs state update for the document. Throws on failure. */
  store(documentName: string, update: Uint8Array): Promise<void>;
}

export class PersistenceNotConfiguredError extends Error {
  constructor() {
    super("Document persistence is not configured. Refusing to load or store.");
    this.name = "PersistenceNotConfiguredError";
  }
}

export class DocumentNotFoundError extends Error {
  constructor() {
    super("Document row not found");
    this.name = "DocumentNotFoundError";
  }
}

/** Used with authMode=disabled: throws on every call. There is deliberately no in-memory fake. */
export class NotConfiguredDocumentStore implements DocumentStore {
  load(): Promise<Uint8Array | null> {
    return Promise.reject(new PersistenceNotConfiguredError());
  }
  store(): Promise<void> {
    return Promise.reject(new PersistenceNotConfiguredError());
  }
}

interface StateRow {
  yjs_state: Buffer | null;
}

export interface PostgresDocumentStoreOptions {
  logger?: Logger;
  reporter?: ErrorReporter;
  /** Replaces the projection function (tests simulate projection failures with it). */
  project?: ProjectionDeps["project"];
}

/** Query access plus dedicated connections for transactions (`pg.Pool` and `Database` fit). */
export type StoreDatabase = Queryable & Connectable;

/**
 * Postgres store (devasya_collab). Binary bytea only.
 *
 * `store` writes the Yjs state, the version bump, the `blocks` projection, the
 * `page_index_status` row and the outbox event in one transaction (contract section 4).
 */
export class PostgresDocumentStore implements DocumentStore {
  private readonly deps: ProjectionDeps;

  constructor(
    private readonly db: StoreDatabase,
    options: PostgresDocumentStoreOptions = {},
  ) {
    const logger = options.logger ?? createLogger("info");
    this.deps = {
      logger,
      reporter: options.reporter ?? createLogOnlyReporter(logger),
      ...(options.project === undefined ? {} : { project: options.project }),
    };
  }

  async load(documentName: string): Promise<Uint8Array | null> {
    const { workspaceId, pageId } = parseDocumentName(documentName);
    const result = await this.db.query<StateRow>(
      "SELECT yjs_state FROM page_documents WHERE page_id = $1::uuid AND workspace_id = $2::uuid",
      [pageId, workspaceId],
    );
    const row = result.rows[0];
    if (row === undefined) throw new DocumentNotFoundError();
    return row.yjs_state === null ? null : new Uint8Array(row.yjs_state);
  }

  async store(documentName: string, update: Uint8Array): Promise<void> {
    const { workspaceId, pageId } = parseDocumentName(documentName);
    await withTransaction(this.db, async (tx) => {
      const result = await tx.query<{ version: string }>(
        `UPDATE page_documents SET yjs_state = $3, version = version + 1
          WHERE page_id = $1::uuid AND workspace_id = $2::uuid
        RETURNING version`,
        [pageId, workspaceId, Buffer.from(update.buffer, update.byteOffset, update.byteLength)],
      );
      const row = result.rows[0];
      if (row === undefined) throw new DocumentNotFoundError();
      // The UPDATE holds the page_documents row lock until commit, so concurrent stores and
      // rebuilds of this page are serialized and revisions only increase.
      await applyProjection(
        tx,
        { workspaceId, pageId, revision: Number(row.version), state: update },
        this.deps,
      );
    });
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
