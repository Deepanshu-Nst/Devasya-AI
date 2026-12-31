import { randomUUID } from "node:crypto";
import pg from "pg";

export const APP_URL =
  process.env["COLLAB_TEST_APP_DATABASE_URL"] ??
  "postgres://devasya_app:devasya_app_dev_password@localhost:5433/devasya";
export const COLLAB_URL =
  process.env["COLLAB_TEST_DATABASE_URL"] ??
  "postgres://devasya_collab:devasya_collab_dev_password@localhost:5433/devasya";

export type Role = "owner" | "editor" | "viewer";

/** Runs `fn` in a transaction with the RLS user context, like the API does. */
async function asUser<T>(
  pool: pg.Pool,
  userId: string,
  fn: (client: pg.PoolClient) => Promise<T>,
): Promise<T> {
  const client = await pool.connect();
  try {
    await client.query("BEGIN");
    await client.query("SELECT set_config('app.user_id', $1, true)", [userId]);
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

export interface SeededWorkspace {
  workspaceId: string;
  ownerId: string;
}

export class Seeder {
  readonly app = new pg.Pool({ connectionString: APP_URL, max: 3 });
  readonly collab = new pg.Pool({ connectionString: COLLAB_URL, max: 3 });

  async close(): Promise<void> {
    await this.app.end();
    await this.collab.end();
  }

  async createUser(): Promise<string> {
    const id = randomUUID();
    await asUser(this.app, id, (c) =>
      c.query("INSERT INTO users (id, display_name) VALUES ($1, $2)", [id, "Test User"]),
    );
    return id;
  }

  async createWorkspace(): Promise<SeededWorkspace> {
    const ownerId = await this.createUser();
    const workspaceId = randomUUID();
    await asUser(this.app, ownerId, async (c) => {
      await c.query(
        "INSERT INTO workspaces (id, name, slug, owner_user_id) VALUES ($1, 'Test', $2, $3)",
        [workspaceId, `t-${workspaceId}`, ownerId],
      );
      await c.query(
        "INSERT INTO memberships (workspace_id, user_id, role) VALUES ($1, $2, 'owner')",
        [workspaceId, ownerId],
      );
    });
    return { workspaceId, ownerId };
  }

  /** Creates a user and adds them to the workspace with the given role. */
  async addMember(ws: SeededWorkspace, role: Role): Promise<string> {
    const userId = await this.createUser();
    await asUser(this.app, ws.ownerId, (c) =>
      c.query("INSERT INTO memberships (workspace_id, user_id, role) VALUES ($1, $2, $3)", [
        ws.workspaceId,
        userId,
        role,
      ]),
    );
    return userId;
  }

  /** Owner changes a member's role (fires the real devasya_access trigger). */
  async changeRole(ws: SeededWorkspace, userId: string, role: Role): Promise<void> {
    await asUser(this.app, ws.ownerId, async (c) => {
      const r = await c.query(
        "UPDATE memberships SET role = $3 WHERE workspace_id = $1 AND user_id = $2",
        [ws.workspaceId, userId, role],
      );
      if (r.rowCount !== 1) throw new Error("role change affected no row");
    });
  }

  /** Owner removes a member (fires the real devasya_access trigger). */
  async removeMember(ws: SeededWorkspace, userId: string): Promise<void> {
    await asUser(this.app, ws.ownerId, async (c) => {
      const r = await c.query("DELETE FROM memberships WHERE workspace_id = $1 AND user_id = $2", [
        ws.workspaceId,
        userId,
      ]);
      if (r.rowCount !== 1) throw new Error("member removal affected no row");
    });
  }

  /** Creates a page and its page_documents row (as the API does). */
  async createPage(ws: SeededWorkspace): Promise<string> {
    const pageId = randomUUID();
    await asUser(this.app, ws.ownerId, async (c) => {
      await c.query(
        "INSERT INTO pages (id, workspace_id, title, created_by) VALUES ($1, $2, '', $3)",
        [pageId, ws.workspaceId, ws.ownerId],
      );
      await c.query("INSERT INTO page_documents (id, workspace_id, page_id) VALUES ($1, $2, $3)", [
        randomUUID(),
        ws.workspaceId,
        pageId,
      ]);
    });
    return pageId;
  }

  /** A page without a page_documents row, to exercise the missing-row path. */
  async createPageWithoutDocument(ws: SeededWorkspace): Promise<string> {
    const pageId = randomUUID();
    await asUser(this.app, ws.ownerId, (c) =>
      c.query("INSERT INTO pages (id, workspace_id, title, created_by) VALUES ($1, $2, '', $3)", [
        pageId,
        ws.workspaceId,
        ws.ownerId,
      ]),
    );
    return pageId;
  }

  async archivePage(ws: SeededWorkspace, pageId: string): Promise<void> {
    await asUser(this.app, ws.ownerId, (c) =>
      c.query("UPDATE pages SET archived_at = now() WHERE id = $1", [pageId]),
    );
  }

  async readDocument(pageId: string): Promise<{ state: Uint8Array | null; version: number }> {
    const r = await this.collab.query<{ yjs_state: Buffer | null; version: string }>(
      "SELECT yjs_state, version FROM page_documents WHERE page_id = $1",
      [pageId],
    );
    const row = r.rows[0];
    if (row === undefined) throw new Error("document row missing");
    return {
      state: row.yjs_state === null ? null : new Uint8Array(row.yjs_state),
      version: Number(row.version),
    };
  }
}
