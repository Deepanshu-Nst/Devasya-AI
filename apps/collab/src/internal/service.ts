import type { Hocuspocus } from "@hocuspocus/server";
import * as Y from "yjs";
import type { Queryable } from "../db.js";
import { formatDocumentName, type DocumentRef } from "../document-name.js";
import type { Logger } from "../logger.js";
import { errorClass, type ErrorReporter } from "../observability.js";
import { snapshotBlocks, type SnapshotBlock } from "./blocks.js";
import { InternalApiError } from "./errors.js";
import {
  CHANGESETS_MAP,
  recordedChangeset,
  runOperations,
  scratchCopy,
  type PlanOutcome,
} from "./mutate.js";
import type { Conflict, DocOp } from "./schema.js";

export interface DocumentServiceDeps {
  /** Lazy: the Hocuspocus instance exists only after the Server was constructed. */
  hocuspocus: () => Hocuspocus;
  db: Queryable;
  logger: Logger;
  reporter: ErrorReporter;
}

/** Context handed to Hocuspocus for the direct connection (never contains tokens). */
export interface ServiceActor {
  userId: string;
  role: "owner" | "editor" | "viewer";
}

export interface SnapshotResult {
  revision: number;
  blocks: SnapshotBlock[];
}

export type ApplyResult =
  | { status: "applied" | "already_applied"; revision: number; inverse_operations: DocOp[] }
  | { status: "conflict"; revision: number; conflicts: Conflict[] };

interface StoredState {
  version: number;
  hasChangeset: boolean;
}

const MAX_OPEN_ATTEMPTS = 3;

type DirectConnection = Awaited<ReturnType<Hocuspocus["openDirectConnection"]>>;

/**
 * Reads and mutates live documents through Hocuspocus direct connections.
 * One operation per document runs at a time (in this process).
 */
export class DocumentService {
  private readonly tails = new Map<string, Promise<void>>();

  constructor(private readonly deps: DocumentServiceDeps) {}

  async snapshot(ref: DocumentRef, actor: ServiceActor): Promise<SnapshotResult> {
    const name = formatDocumentName(ref);
    return this.exclusive(name, async () => {
      const stored = await this.readStored(ref, null);
      const connection = await this.open(name, ref, actor);
      try {
        const doc = connection.document;
        if (doc === null) throw new Error("direct connection closed");
        return { revision: stored.version, blocks: snapshotBlocks(doc) };
      } finally {
        await this.releaseWithoutStore(connection);
      }
    });
  }

  async apply(
    ref: DocumentRef,
    actor: ServiceActor,
    changesetId: string,
    operations: DocOp[],
  ): Promise<ApplyResult> {
    const name = formatDocumentName(ref);
    return this.exclusive(name, async () => {
      const before = await this.readStored(ref, changesetId);
      const connection = await this.open(name, ref, actor);
      let stored = false;
      try {
        const doc = connection.document;
        if (doc === null) throw new Error("direct connection closed");

        const recorded = recordedChangeset(doc, changesetId);
        if (recorded !== null) {
          // Re-apply: nothing to mutate. If the first attempt never reached the database
          // (store failed), persist now instead of reporting a state that is not durable.
          if (before.hasChangeset) {
            return {
              status: "already_applied",
              revision: before.version,
              inverse_operations: recorded.inverse,
            };
          }
          stored = true;
          await connection.disconnect();
          const after = await this.readStored(ref, changesetId);
          if (!after.hasChangeset) throw this.persistFailed();
          return {
            status: "already_applied",
            revision: after.version,
            inverse_operations: recorded.inverse,
          };
        }

        let outcome: PlanOutcome | null = null;
        await connection.transact((document) => {
          // Check and mutate in one synchronous span: no other update can interleave.
          const scratch = scratchCopy(document);
          let plan: PlanOutcome;
          try {
            plan = runOperations(scratch, operations, true);
          } finally {
            scratch.destroy();
          }
          outcome = plan;
          if (plan.status === "conflict") return;
          const live = runOperations(document, operations, false);
          if (live.status !== "ok") throw new Error("live apply diverged from the dry run");
          document.getMap(CHANGESETS_MAP).set(changesetId, {
            inverse: JSON.parse(JSON.stringify(plan.inverse)) as unknown,
          });
        });
        const result = outcome as PlanOutcome | null;
        if (result === null) throw new Error("apply produced no outcome");
        if (result.status === "conflict") {
          return { status: "conflict", revision: before.version, conflicts: result.conflicts };
        }

        // Store now through the normal store hooks (version bump, projection, outbox).
        stored = true;
        await connection.disconnect();
        const after = await this.readStored(ref, changesetId);
        if (!after.hasChangeset) throw this.persistFailed();
        return {
          status: "applied",
          revision: after.version,
          inverse_operations: result.inverse,
        };
      } finally {
        if (!stored) await this.releaseWithoutStore(connection);
      }
    });
  }

  private persistFailed(): InternalApiError {
    return new InternalApiError(
      500,
      "internal_error",
      "Document could not be persisted",
      "persist_failed",
    );
  }

  /** page_documents.version plus whether the stored state carries the changeset marker. */
  private async readStored(ref: DocumentRef, changesetId: string | null): Promise<StoredState> {
    const result = await this.deps.db.query<{ version: string; yjs_state: Buffer | null }>(
      `SELECT version, ${changesetId === null ? "NULL::bytea" : "yjs_state"} AS yjs_state
         FROM page_documents WHERE page_id = $1::uuid AND workspace_id = $2::uuid`,
      [ref.pageId, ref.workspaceId],
    );
    const row = result.rows[0];
    if (row === undefined) throw new InternalApiError(404, "not_found", "Page not found");
    let hasChangeset = false;
    if (changesetId !== null && row.yjs_state !== null) {
      const doc = new Y.Doc();
      try {
        Y.applyUpdate(doc, new Uint8Array(row.yjs_state));
        hasChangeset = doc.getMap(CHANGESETS_MAP).has(changesetId);
      } finally {
        doc.destroy();
      }
    }
    return { version: Number(row.version), hasChangeset };
  }

  private async open(
    name: string,
    ref: DocumentRef,
    actor: ServiceActor,
  ): Promise<DirectConnection> {
    const hocuspocus = this.deps.hocuspocus();
    for (let attempt = 0; attempt < MAX_OPEN_ATTEMPTS; attempt += 1) {
      const connection = await hocuspocus.openDirectConnection(name, {
        userId: actor.userId,
        role: actor.role,
        workspaceId: ref.workspaceId,
        pageId: ref.pageId,
        internal: true,
      });
      // The document may have been unloaded between loading it and registering our
      // connection; then this handle is stale and we open again.
      if (connection.document !== null && hocuspocus.documents.get(name) === connection.document) {
        return connection;
      }
      connection.document?.removeDirectConnection();
    }
    throw new InternalApiError(500, "internal_error", "Document is busy", "open_failed");
  }

  /** Drops our direct connection without storing (nothing was mutated), unloading if idle. */
  private async releaseWithoutStore(connection: DirectConnection): Promise<void> {
    const document = connection.document;
    if (document === null) return;
    const hocuspocus = this.deps.hocuspocus();
    try {
      document.removeDirectConnection();
      connection.document = null;
      if (document.getConnectionsCount() === 0) await hocuspocus.unloadDocument(document);
    } catch (error) {
      this.deps.logger.warn("direct connection release failed", { errorClass: errorClass(error) });
    }
  }

  private async exclusive<T>(name: string, fn: () => Promise<T>): Promise<T> {
    const previous = this.tails.get(name) ?? Promise.resolve();
    let release: () => void = () => undefined;
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    const tail = previous.then(() => gate);
    this.tails.set(name, tail);
    await previous;
    try {
      return await fn();
    } finally {
      release();
      if (this.tails.get(name) === tail) this.tails.delete(name);
    }
  }
}
