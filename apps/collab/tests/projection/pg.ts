import pg from "pg";
import type { Seeder, SeededWorkspace } from "../support/db.js";

export const WORKER_URL =
  process.env["COLLAB_TEST_WORKER_DATABASE_URL"] ??
  "postgres://devasya_worker:devasya_worker_dev_password@localhost:5433/devasya";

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
  heading_context: string;
  properties: unknown;
  source_revision: number;
  content_hash: string;
}

export interface StatusRow {
  status: string;
  projected_revision: number;
  block_count: number;
  failed_stage: string | null;
  last_error: string | null;
}

export interface EventRow {
  event_type: string;
  actor_user_id: string | null;
  aggregate_type: string;
  payload: Record<string, unknown>;
}

/** Reads what a workspace member sees (RLS), and what the worker sees for the outbox. */
export class Inspector {
  readonly worker = new pg.Pool({ connectionString: WORKER_URL, max: 2 });

  constructor(
    private readonly seed: Seeder,
    private readonly ws: SeededWorkspace,
  ) {}

  async close(): Promise<void> {
    await this.worker.end();
  }

  private async asOwner<T>(fn: (c: pg.PoolClient) => Promise<T>): Promise<T> {
    const client = await this.seed.app.connect();
    try {
      await client.query("BEGIN");
      await client.query("SELECT set_config('app.user_id', $1, true)", [this.ws.ownerId]);
      const result = await fn(client);
      await client.query("COMMIT");
      return result;
    } catch (error) {
      await client.query("ROLLBACK");
      throw error;
    } finally {
      client.release();
    }
  }

  blocks(pageId: string): Promise<BlockRow[]> {
    return this.asOwner(async (c) => {
      const r = await c.query<Omit<BlockRow, "source_revision"> & { source_revision: string }>(
        `SELECT id, source_block_id, block_type, parent_block_id, position, ordinal, depth, text,
                heading_path, heading_context, properties, source_revision,
                encode(content_hash, 'hex') AS content_hash
           FROM blocks WHERE page_id = $1 ORDER BY ordinal`,
        [pageId],
      );
      return r.rows.map((row) => ({ ...row, source_revision: Number(row.source_revision) }));
    });
  }

  status(pageId: string): Promise<StatusRow | undefined> {
    return this.asOwner(async (c) => {
      const r = await c.query<
        Omit<StatusRow, "projected_revision"> & { projected_revision: string }
      >(
        `SELECT status, projected_revision, block_count, failed_stage, last_error
           FROM page_index_status WHERE page_id = $1`,
        [pageId],
      );
      const row = r.rows[0];
      return row === undefined
        ? undefined
        : { ...row, projected_revision: Number(row.projected_revision) };
    });
  }

  async events(pageId: string): Promise<EventRow[]> {
    const r = await this.worker.query<EventRow>(
      `SELECT event_type, actor_user_id, aggregate_type, payload FROM outbox_events
        WHERE aggregate_id = $1 AND event_type = 'page.projection.updated'
        ORDER BY created_at, id`,
      [pageId],
    );
    return r.rows;
  }
}
