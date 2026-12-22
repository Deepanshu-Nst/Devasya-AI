import { createHash, timingSafeEqual } from "node:crypto";
import { jwtVerify } from "jose";
import type { Queryable } from "../db.js";
import { InternalApiError, unauthorized } from "./errors.js";

export const ISSUER = "devasya-api";
export const AUDIENCE = "devasya-collab-internal";
export const MAX_TOKEN_LIFETIME_S = 60;
export const REPLAY_WINDOW_MS = 120_000;
const MAX_JTI_ENTRIES = 50_000;
const CLOCK_TOLERANCE_S = 5;

export type InternalOp = "snapshot" | "apply";

export interface VerifiedClaims {
  sub: string;
  ws: string;
  page: string;
  op: InternalOp;
  jti: string;
}

/** In-memory replay cache: a jti is accepted once within REPLAY_WINDOW_MS. */
export class JtiCache {
  private readonly seen = new Map<string, number>();

  constructor(private readonly now: () => number = Date.now) {}

  /** Returns false when the jti was already used. Throws when the cache is full. */
  claim(jti: string): boolean {
    const now = this.now();
    if (this.seen.size >= MAX_JTI_ENTRIES / 2) this.prune(now);
    const expires = this.seen.get(jti);
    if (expires !== undefined && expires > now) return false;
    if (this.seen.size >= MAX_JTI_ENTRIES) {
      throw new InternalApiError(500, "internal_error", "Replay cache is full", "jti_cache_full");
    }
    this.seen.set(jti, now + REPLAY_WINDOW_MS);
    return true;
  }

  private prune(now: number): void {
    for (const [jti, expires] of this.seen) if (expires <= now) this.seen.delete(jti);
  }

  get size(): number {
    return this.seen.size;
  }
}

function bearerToken(header: string | string[] | undefined): string {
  if (typeof header !== "string") throw unauthorized("missing_authorization");
  const match = /^Bearer ([A-Za-z0-9._-]+)$/.exec(header);
  const token = match?.[1];
  if (token === undefined) throw unauthorized("malformed_authorization");
  return token;
}

function str(value: unknown): string | null {
  return typeof value === "string" && value !== "" ? value : null;
}

export function sha256Hex(body: Buffer): string {
  return createHash("sha256").update(body).digest("hex");
}

/**
 * Verifies the HS256 token and its binding to the exact request body. Does not touch the
 * replay cache: that is done by `claimJti` after the body matched the claims, so a request
 * that fails later cannot burn a jti, and an unauthenticated one never fills the cache.
 */
export async function verifyInternalToken(
  authorization: string | string[] | undefined,
  rawBody: Buffer,
  secret: Uint8Array,
  nowMs: number = Date.now(),
): Promise<VerifiedClaims> {
  const token = bearerToken(authorization);
  let payload;
  try {
    ({ payload } = await jwtVerify(token, secret, {
      algorithms: ["HS256"],
      issuer: ISSUER,
      audience: AUDIENCE,
      requiredClaims: ["exp", "iat", "sub", "jti"],
      clockTolerance: CLOCK_TOLERANCE_S,
      currentDate: new Date(nowMs),
    }));
  } catch (error) {
    throw unauthorized(error instanceof Error ? error.constructor.name : "verify_failed");
  }
  const { iat, exp } = payload;
  if (typeof iat !== "number" || typeof exp !== "number") throw unauthorized("missing_times");
  if (exp - iat > MAX_TOKEN_LIFETIME_S) throw unauthorized("lifetime_too_long");
  if (iat > Math.floor(nowMs / 1000) + CLOCK_TOLERANCE_S) throw unauthorized("iat_in_future");

  const sub = str(payload.sub);
  const ws = str(payload["ws"]);
  const page = str(payload["page"]);
  const op = payload["op"];
  const jti = str(payload.jti);
  const bodyHash = str(payload["body"]);
  if (sub === null || ws === null || page === null || jti === null || bodyHash === null) {
    throw unauthorized("missing_claims");
  }
  if (op !== "snapshot" && op !== "apply") throw unauthorized("bad_op");
  if (jti.length > 128) throw unauthorized("jti_too_long");

  const expected = Buffer.from(sha256Hex(rawBody), "utf8");
  const actual = Buffer.from(bodyHash.toLowerCase(), "utf8");
  if (expected.length !== actual.length || !timingSafeEqual(expected, actual)) {
    throw unauthorized("body_hash_mismatch");
  }
  return { sub, ws, page, op, jti };
}

export type MemberRole = "owner" | "editor" | "viewer";

export interface PageAccess {
  role: MemberRole | null;
  archived: boolean;
}

/**
 * One query as devasya_collab (same tables as `PostgresDocumentAuthorizer`): the page in the
 * given workspace plus the caller's membership. null: no such page in that workspace.
 */
export async function loadPageAccess(
  db: Queryable,
  userId: string,
  workspaceId: string,
  pageId: string,
): Promise<PageAccess | null> {
  const result = await db.query<{ archived: boolean; role: string | null }>(
    `SELECT (p.archived_at IS NOT NULL) AS archived, m.role::text AS role
       FROM pages p
       LEFT JOIN memberships m
         ON m.workspace_id = p.workspace_id AND m.user_id = $3::uuid
      WHERE p.id = $1::uuid AND p.workspace_id = $2::uuid`,
    [pageId, workspaceId, userId],
  );
  const row = result.rows[0];
  if (row === undefined) return null;
  const role =
    row.role === "owner" || row.role === "editor" || row.role === "viewer" ? row.role : null;
  return { role, archived: row.archived };
}
