import * as Y from "yjs";
import type { Queryable } from "../db.js";
import type { Logger } from "../logger.js";
import { errorClass, type ErrorReporter } from "../observability.js";
import { projectDocument } from "./project.js";
import type { ProjectedBlock } from "./types.js";
import { writeProjection, type WriteResult } from "./write.js";

export type ProjectDocument = (doc: Y.Doc, pageId: string) => ProjectedBlock[];

export interface ProjectionDeps {
  logger: Logger;
  reporter: ErrorReporter;
  /** Replaceable in tests to simulate projection failures. */
  project?: ProjectDocument;
}

export interface ProjectionInput {
  workspaceId: string;
  pageId: string;
  /** `page_documents.version` that `state` belongs to. */
  revision: number;
  /** Full Yjs state (`Y.encodeStateAsUpdate`), or null for a document that was never stored. */
  state: Uint8Array | null;
}

export type ProjectionOutcome =
  | ({ status: "projected"; blockCount: number } & WriteResult)
  | { status: "stale" }
  | { status: "failed"; errorClass: string };

const SAVEPOINT = "block_projection";

/** PostgreSQL data-dependent errors (class 22 data exception, 23 integrity violation). */
function isDataError(error: unknown): boolean {
  const code = (error as { code?: unknown } | null)?.code;
  return typeof code === "string" && (code.startsWith("22") || code.startsWith("23"));
}

const UPSERT_STATUS = `
INSERT INTO page_index_status (page_id, workspace_id, status, projected_revision, block_count)
VALUES ($1::uuid, $2::uuid, 'pending', $3::bigint, $4::int)
ON CONFLICT (page_id) DO UPDATE SET
       status = 'pending', projected_revision = $3::bigint, block_count = $4::int,
       failed_stage = NULL, last_error = NULL, last_error_at = NULL
 WHERE page_index_status.projected_revision <= $3::bigint`;
// devasya_collab has no SELECT on block_count/failed_stage/..., and EXCLUDED.<column> needs it,
// so the update uses the parameters directly.

const FAIL_STATUS = `
INSERT INTO page_index_status (page_id, workspace_id, status, projected_revision, block_count,
                               failed_stage, last_error, last_error_at)
VALUES ($1::uuid, $2::uuid, 'failed', 0, 0, 'projection', $3::text, now())
ON CONFLICT (page_id) DO UPDATE SET
       status = 'failed', failed_stage = 'projection', last_error = $3::text,
       last_error_at = now()`;

const OUTBOX = `
INSERT INTO outbox_events (workspace_id, actor_user_id, aggregate_type, aggregate_id, event_type, payload)
VALUES ($1::uuid, NULL, 'page', $2::uuid, 'page.projection.updated', $3::jsonb)`;

async function markFailed(
  tx: Queryable,
  input: ProjectionInput,
  error: unknown,
  deps: ProjectionDeps,
): Promise<ProjectionOutcome> {
  const cls = errorClass(error);
  await tx.query(FAIL_STATUS, [input.pageId, input.workspaceId, cls.slice(0, 200)]);
  // Class and identifiers only: document text must never reach logs.
  deps.logger.error("block projection failed", {
    pageId: input.pageId,
    revision: input.revision,
    errorClass: cls,
  });
  deps.reporter.capture(error, { operation: "projection" });
  return { status: "failed", errorClass: cls };
}

/**
 * Projects `input.state` into `blocks`, the status row and the outbox, inside the caller's
 * transaction (which must already hold the `page_documents` row lock).
 *
 * A projection error (a bug or data the schema rejects) is recorded in `page_index_status`
 * and returned as `failed`; the caller still commits the Yjs state. Infrastructure errors
 * (connection loss, timeouts, permissions) are rethrown so the transaction rolls back.
 */
export async function applyProjection(
  tx: Queryable,
  input: ProjectionInput,
  deps: ProjectionDeps,
): Promise<ProjectionOutcome> {
  let blocks: ProjectedBlock[];
  try {
    const doc = new Y.Doc();
    if (input.state !== null) Y.applyUpdate(doc, input.state);
    blocks = (deps.project ?? projectDocument)(doc, input.pageId);
  } catch (error) {
    return markFailed(tx, input, error, deps);
  }

  await tx.query(`SAVEPOINT ${SAVEPOINT}`);
  let written: WriteResult;
  try {
    written = await writeProjection(tx, { ...input, blocks });
    if (written.written) {
      await tx.query(UPSERT_STATUS, [
        input.pageId,
        input.workspaceId,
        input.revision,
        blocks.length,
      ]);
      await tx.query(OUTBOX, [
        input.workspaceId,
        input.pageId,
        JSON.stringify({
          page_id: input.pageId,
          revision: input.revision,
          block_count: blocks.length,
          v: 1,
        }),
      ]);
    }
    await tx.query(`RELEASE SAVEPOINT ${SAVEPOINT}`);
  } catch (error) {
    if (!isDataError(error)) throw error;
    await tx.query(`ROLLBACK TO SAVEPOINT ${SAVEPOINT}`);
    return markFailed(tx, input, error, deps);
  }
  if (!written.written) return { status: "stale" };
  return { status: "projected", blockCount: blocks.length, ...written };
}
