import type { Queryable } from "../db.js";
import { canonicalJson } from "./text.js";
import type { ProjectedBlock } from "./types.js";

export interface WriteInput {
  workspaceId: string;
  pageId: string;
  /** `page_documents.version` of the state that was projected. */
  revision: number;
  blocks: ProjectedBlock[];
}

export interface WriteResult {
  /** False when a newer projection already exists and nothing was written. */
  written: boolean;
  inserted: number;
  updated: number;
  unchanged: number;
  deleted: number;
}

interface ExistingRow {
  id: string;
  source_block_id: string | null;
  parent_block_id: string | null;
  block_type: string;
  position: number;
  ordinal: number;
  depth: number;
  content_hash: Buffer | null;
}

/*
 * devasya_collab has column-level SELECT on `blocks` (not on text/properties/...), and
 * ON CONFLICT DO UPDATE would need SELECT on every EXCLUDED column it reads. New rows are
 * therefore INSERTed and existing rows UPDATEd from the same unnest()ed arrays.
 */
const ARRAYS = `unnest($4::uuid[], $5::text[], $6::text[], $7::uuid[], $8::text[], $9::int[], $10::int[],
              $11::int[], $12::text[], $13::text[], $14::text[], $15::text[])
       AS u(id, source_block_id, block_type, parent_block_id, properties, position, ordinal,
            depth, text, heading_path, heading_context, content_hash)`;

const HEADING_PATH = `ARRAY(SELECT h.value FROM jsonb_array_elements_text(u.heading_path::jsonb)
             WITH ORDINALITY AS h(value, n) ORDER BY h.n)`;

const INSERT = `
INSERT INTO blocks (id, workspace_id, page_id, source_block_id, block_type, parent_block_id,
                    properties, position, ordinal, depth, text, heading_path, heading_context,
                    content_hash, source_revision)
SELECT u.id, $1::uuid, $2::uuid, u.source_block_id, u.block_type, u.parent_block_id,
       u.properties::jsonb, u.position, u.ordinal, u.depth, u.text, ${HEADING_PATH},
       u.heading_context, decode(u.content_hash, 'hex'), $3::bigint
  FROM ${ARRAYS}
 ORDER BY u.ordinal`;

const UPDATE = `
UPDATE blocks b SET block_type = u.block_type, parent_block_id = u.parent_block_id,
       properties = u.properties::jsonb, position = u.position, ordinal = u.ordinal,
       depth = u.depth, text = u.text, heading_path = ${HEADING_PATH},
       heading_context = u.heading_context, content_hash = decode(u.content_hash, 'hex'),
       source_revision = $3::bigint
  FROM ${ARRAYS}
 WHERE b.id = u.id AND b.workspace_id = $1::uuid AND b.page_id = $2::uuid
   AND b.source_revision <= $3::bigint`;

function arrays(
  workspaceId: string,
  pageId: string,
  revision: number,
  rows: ProjectedBlock[],
): unknown[] {
  return [
    workspaceId,
    pageId,
    revision,
    rows.map((b) => b.id),
    rows.map((b) => b.sourceBlockId),
    rows.map((b) => b.blockType),
    rows.map((b) => b.parentId),
    rows.map((b) => canonicalJson(b.properties)),
    rows.map((b) => b.position),
    rows.map((b) => b.ordinal),
    rows.map((b) => b.depth),
    rows.map((b) => b.text),
    rows.map((b) => JSON.stringify(b.headingPath)),
    rows.map((b) => b.headingContext),
    rows.map((b) => b.contentHash.toString("hex")),
  ];
}

function sameRow(row: ExistingRow, block: ProjectedBlock): boolean {
  return (
    row.block_type === block.blockType &&
    row.parent_block_id === block.parentId &&
    row.position === block.position &&
    row.ordinal === block.ordinal &&
    row.depth === block.depth &&
    row.content_hash !== null &&
    row.content_hash.equals(block.contentHash)
  );
}

/**
 * Diffs `blocks` against the stored rows of the page and applies the difference in one
 * ordering that is safe for `parent_block_id ... ON DELETE CASCADE`: changed rows are
 * upserted first (children are re-pointed away from doomed parents), removed rows last.
 * Must run inside the transaction that holds the `page_documents` row lock.
 */
export async function writeProjection(tx: Queryable, input: WriteInput): Promise<WriteResult> {
  const { workspaceId, pageId, revision, blocks } = input;
  const status = await tx.query<{ projected_revision: string }>(
    "SELECT projected_revision FROM page_index_status WHERE page_id = $1::uuid",
    [pageId],
  );
  const projected = status.rows[0];
  if (projected !== undefined && Number(projected.projected_revision) > revision) {
    return { written: false, inserted: 0, updated: 0, unchanged: 0, deleted: 0 };
  }

  const existing = await tx.query<ExistingRow>(
    `SELECT id, source_block_id, parent_block_id, block_type, position, ordinal, depth, content_hash
       FROM blocks WHERE workspace_id = $1::uuid AND page_id = $2::uuid`,
    [workspaceId, pageId],
  );
  const byId = new Map(existing.rows.map((r) => [r.id, r]));
  const wanted = new Set(blocks.map((b) => b.id));
  const wantedSources = new Set(blocks.map((b) => b.sourceBlockId));
  const changed = blocks.filter((b) => {
    const row = byId.get(b.id);
    return row === undefined || !sameRow(row, b);
  });
  const removed = existing.rows.filter((r) => !wanted.has(r.id)).map((r) => r.id);
  // A leftover row (older id scheme) holding a source id we now need would violate
  // uq_blocks_page_source_block_id, so such rows go first.
  const clashing = existing.rows
    .filter(
      (r) =>
        !wanted.has(r.id) && r.source_block_id !== null && wantedSources.has(r.source_block_id),
    )
    .map((r) => r.id);

  if (clashing.length > 0) {
    await tx.query(
      "DELETE FROM blocks WHERE workspace_id = $1::uuid AND page_id = $2::uuid AND id = ANY($3::uuid[])",
      [workspaceId, pageId, clashing],
    );
  }
  const added = changed.filter((b) => !byId.has(b.id));
  const modified = changed.filter((b) => byId.has(b.id));
  if (added.length > 0) await tx.query(INSERT, arrays(workspaceId, pageId, revision, added));
  if (modified.length > 0) await tx.query(UPDATE, arrays(workspaceId, pageId, revision, modified));
  const doomed = removed.filter((id) => !clashing.includes(id));
  if (doomed.length > 0) {
    await tx.query(
      "DELETE FROM blocks WHERE workspace_id = $1::uuid AND page_id = $2::uuid AND id = ANY($3::uuid[])",
      [workspaceId, pageId, doomed],
    );
  }
  return {
    written: true,
    inserted: added.length,
    updated: modified.length,
    unchanged: blocks.length - changed.length,
    deleted: removed.length,
  };
}
