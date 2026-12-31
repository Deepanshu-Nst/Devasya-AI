import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

/**
 * Read-only Postgres access for E2E assertions on the derived knowledge tables; every
 * statement is a SELECT. Column-level grants split what each restricted role may read:
 *   - `devasya_collab` (writes the projection): structure columns of `blocks`
 *     (type, depth, parent, position, ordinal, source ids/revision) and `page_documents`.
 *   - `devasya_worker` (indexer): `text`, `heading_path` and `page_index_status`.
 * Both are queried and joined by block id. `pg` is not a dependency of the web app: it is
 * resolved from apps/collab, which already depends on it.
 */
interface PgClient {
  connect(): Promise<void>;
  query<T = Record<string, unknown>>(text: string, values?: unknown[]): Promise<{ rows: T[] }>;
  end(): Promise<void>;
}
type PgModule = { Client: new (config: { connectionString: string }) => PgClient };

const collabRequire = createRequire(
  fileURLToPath(new URL("../../../collab/package.json", import.meta.url)),
);

// Local development placeholders only (see the repository .env.example).
const collabUrl =
  process.env.COLLAB_DATABASE_URL ??
  "postgres://devasya_collab:devasya_collab_dev_password@localhost:5433/devasya_e2e";
const workerUrl =
  process.env.E2E_WORKER_PG_URL ??
  "postgres://devasya_worker:devasya_worker_dev_password@localhost:5433/devasya_e2e";

export interface BlockRow {
  id: string;
  source_block_id: string;
  block_type: string;
  parent_block_id: string | null;
  position: number;
  ordinal: number;
  depth: number;
  text: string;
  heading_path: string[];
  source_revision: number;
}

export interface IndexStatus {
  status: string;
  projected_revision: number;
  indexed_revision: number | null;
  embedding_model: string | null;
  block_count: number;
  embedded_count: number;
}

async function withClient<T>(
  connectionString: string,
  fn: (client: PgClient) => Promise<T>,
): Promise<T> {
  const { Client } = collabRequire("pg") as PgModule;
  const client = new Client({ connectionString });
  await client.connect();
  try {
    return await fn(client);
  } finally {
    await client.end();
  }
}

type Structure = Omit<BlockRow, "text" | "heading_path">;

async function readBlocksOnce(pageId: string): Promise<BlockRow[]> {
  const structure = await withClient(collabUrl, async (client) => {
    const { rows } = await client.query<Structure>(
      `SELECT id::text, source_block_id, block_type, parent_block_id::text, position, ordinal,
              depth, source_revision::int
         FROM blocks WHERE page_id = $1 ORDER BY ordinal`,
      [pageId],
    );
    return rows;
  });
  const content = await withClient(workerUrl, async (client) => {
    const { rows } = await client.query<{
      id: string;
      text: string;
      heading_path: string[];
      source_revision: number;
    }>("SELECT id::text, text, heading_path, source_revision::int FROM blocks WHERE page_id = $1", [
      pageId,
    ]);
    return new Map(rows.map((r) => [r.id, r]));
  });
  // The two reads are separate transactions: a concurrent projection can land in between.
  // Rows whose revision differs mean the snapshot is torn; the caller retries.
  const torn =
    structure.length !== content.size ||
    structure.some((row) => content.get(row.id)?.source_revision !== row.source_revision);
  if (torn) throw new TornRead();
  return structure.map((row) => ({
    ...row,
    text: content.get(row.id)!.text,
    heading_path: content.get(row.id)!.heading_path,
  }));
}

class TornRead extends Error {}

/** Consistent snapshot of the page's projected blocks (retries torn reads). */
export async function getBlocks(pageId: string): Promise<BlockRow[]> {
  for (let attempt = 0; ; attempt += 1) {
    try {
      return await readBlocksOnce(pageId);
    } catch (error) {
      if (!(error instanceof TornRead) || attempt >= 10) throw error;
    }
  }
}

export function getPageVersion(pageId: string): Promise<number> {
  return withClient(collabUrl, async (client) => {
    const { rows } = await client.query<{ version: number }>(
      "SELECT version::int AS version FROM page_documents WHERE page_id = $1",
      [pageId],
    );
    return rows[0]?.version ?? 0;
  });
}

export function getIndexStatus(pageId: string): Promise<IndexStatus | null> {
  return withClient(workerUrl, async (client) => {
    const { rows } = await client.query<IndexStatus>(
      `SELECT status, projected_revision::int, indexed_revision::int, embedding_model,
              block_count, embedded_count
         FROM page_index_status WHERE page_id = $1`,
      [pageId],
    );
    return rows[0] ?? null;
  });
}
