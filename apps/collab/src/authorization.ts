import type { Queryable } from "./db.js";
import type { DocumentRef } from "./document-name.js";

export type Role = "owner" | "editor" | "viewer";

export interface DocumentGrant {
  userId: string;
  workspaceId: string;
  pageId: string;
  role: Role;
}

export interface DocumentAuthorizer {
  /** Returns the grant, or null when access must be denied. Throws on infrastructure errors. */
  authorize(userId: string, ref: DocumentRef): Promise<DocumentGrant | null>;
}

interface AuthzRow {
  workspace_id: string;
  archived: boolean;
  role: string | null;
}

const AUTHZ_SQL = `
  SELECT p.workspace_id::text AS workspace_id,
         (p.archived_at IS NOT NULL) AS archived,
         m.role::text AS role
    FROM pages p
    LEFT JOIN memberships m
      ON m.workspace_id = p.workspace_id AND m.user_id = $2::uuid
   WHERE p.id = $1::uuid`;

function isRole(value: string | null): value is Role {
  return value === "owner" || value === "editor" || value === "viewer";
}

/** One query as devasya_collab: page by id plus the caller's membership. */
export class PostgresDocumentAuthorizer implements DocumentAuthorizer {
  constructor(private readonly db: Queryable) {}

  async authorize(userId: string, ref: DocumentRef): Promise<DocumentGrant | null> {
    const result = await this.db.query<AuthzRow>(AUTHZ_SQL, [ref.pageId, userId]);
    const row = result.rows[0];
    if (row === undefined) return null;
    if (row.workspace_id !== ref.workspaceId) return null;
    if (row.archived) return null;
    if (!isRole(row.role)) return null;
    return { userId, workspaceId: ref.workspaceId, pageId: ref.pageId, role: row.role };
  }
}
