import { withTransaction, type Connectable, type Queryable } from "../db.js";
import { applyProjection, type ProjectionDeps, type ProjectionOutcome } from "./apply.js";

export interface RebuildScope {
  workspaceId: string;
  /** Omit to rebuild every page of the workspace. */
  pageId?: string;
}

export interface RebuildSummary {
  pages: number;
  projected: number;
  failed: number;
  stale: number;
  missing: number;
}

interface DocumentRow {
  yjs_state: Buffer | null;
  version: string;
}

/**
 * Re-projects stored Yjs state at its current version, without bumping the version. Each
 * page runs in its own transaction holding `SELECT ... FOR UPDATE` on `page_documents`, so
 * a concurrent store of the same page waits and then projects the newer state on top.
 */
export async function rebuildProjection(
  db: Connectable & Queryable,
  scope: RebuildScope,
  deps: ProjectionDeps,
): Promise<RebuildSummary> {
  const pageIds =
    scope.pageId !== undefined
      ? [scope.pageId]
      : (
          await db.query<{ page_id: string }>(
            "SELECT page_id FROM page_documents WHERE workspace_id = $1::uuid ORDER BY page_id",
            [scope.workspaceId],
          )
        ).rows.map((r) => r.page_id);

  const summary: RebuildSummary = { pages: 0, projected: 0, failed: 0, stale: 0, missing: 0 };
  for (const pageId of pageIds) {
    summary.pages += 1;
    const outcome = await withTransaction(
      db,
      async (tx): Promise<ProjectionOutcome | "missing"> => {
        const result = await tx.query<DocumentRow>(
          `SELECT yjs_state, version FROM page_documents
            WHERE page_id = $1::uuid AND workspace_id = $2::uuid FOR UPDATE`,
          [pageId, scope.workspaceId],
        );
        const row = result.rows[0];
        if (row === undefined) return "missing";
        return applyProjection(
          tx,
          {
            workspaceId: scope.workspaceId,
            pageId,
            revision: Number(row.version),
            state: row.yjs_state === null ? null : new Uint8Array(row.yjs_state),
          },
          deps,
        );
      },
    );
    if (outcome === "missing") summary.missing += 1;
    else if (outcome.status === "projected") summary.projected += 1;
    else if (outcome.status === "failed") summary.failed += 1;
    else summary.stale += 1;
  }
  return summary;
}
