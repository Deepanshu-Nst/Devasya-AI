import type { Queryable } from "../db.js";
import type { Logger } from "../logger.js";
import { errorClass } from "../observability.js";
import type { SessionRegistry } from "./registry.js";
import type { CloseCategory, Session } from "./types.js";

/** One row per distinct (page, user, workspace) tuple; no per-socket queries. */
const RECHECK_SQL = `
  SELECT t.page_id::text AS page_id,
         t.user_id::text AS user_id,
         p.workspace_id::text AS page_workspace_id,
         (p.archived_at IS NOT NULL) AS archived,
         m.role::text AS role
    FROM unnest($1::uuid[], $2::uuid[]) AS t(page_id, user_id)
    LEFT JOIN pages p ON p.id = t.page_id
    LEFT JOIN memberships m ON m.workspace_id = p.workspace_id AND m.user_id = t.user_id`;

const BATCH = 500;

interface RecheckRow {
  page_id: string;
  user_id: string;
  page_workspace_id: string | null;
  archived: boolean | null;
  role: string | null;
}

export interface RecheckOptions {
  db: Queryable;
  registry: SessionRegistry;
  logger: Logger;
  maxStalenessMs: number;
  /** A check slower than this counts as failed. */
  checkTimeoutMs?: number;
  now?: () => number;
}

/** Re-authorises live sessions against Postgres in batches and enforces staleness. */
export class AccessRechecker {
  private running: Promise<void> | null = null;
  private rerun = false;
  private readonly now: () => number;
  private readonly timeoutMs: number;
  lastSuccessAt: number | null = null;
  lastFailureAt: number | null = null;

  constructor(private readonly options: RecheckOptions) {
    this.now = options.now ?? Date.now;
    this.timeoutMs = options.checkTimeoutMs ?? 10_000;
  }

  /** Re-authorises every live session. Concurrent calls coalesce into one extra pass. */
  sweep(): Promise<void> {
    if (this.running !== null) {
      this.rerun = true;
      return this.running;
    }
    const run = (async (): Promise<void> => {
      try {
        let again = true;
        while (again) {
          this.rerun = false;
          await this.check(this.options.registry.live());
          again = this.rerunRequested();
        }
      } finally {
        this.running = null;
      }
    })();
    this.running = run;
    return run;
  }

  private rerunRequested(): boolean {
    return this.rerun;
  }

  /**
   * Checks the given sessions. Never throws: on a database failure the sessions keep
   * their last verification time and `enforceStaleness` decides when they must go.
   */
  async check(sessions: Session[]): Promise<boolean> {
    const live = sessions.filter((s) => !s.closed);
    if (live.length === 0) return true;
    const startedAt = this.now();
    try {
      const rows = await this.withTimeout(this.query(live));
      for (const session of live) this.apply(session, rows, startedAt);
      this.lastSuccessAt = this.now();
      return true;
    } catch (error) {
      this.lastFailureAt = this.now();
      this.options.logger.warn("authorisation re-check failed", { errorClass: errorClass(error) });
      this.enforceStaleness();
      return false;
    }
  }

  /** Closes sessions whose last successful authorisation is too old (fail closed). */
  enforceStaleness(): number {
    const cutoff = this.now() - this.options.maxStalenessMs;
    let closed = 0;
    for (const session of this.options.registry.live()) {
      if (session.verifiedAtMs < cutoff && this.options.registry.close(session, "authz_stale")) {
        closed += 1;
      }
    }
    return closed;
  }

  private async query(sessions: Session[]): Promise<Map<string, RecheckRow>> {
    const pairs = new Map<string, { pageId: string; userId: string }>();
    for (const s of sessions) pairs.set(pairKey(s.pageId, s.userId), s);
    const all = [...pairs.values()];
    const rows = new Map<string, RecheckRow>();
    for (let i = 0; i < all.length; i += BATCH) {
      const chunk = all.slice(i, i + BATCH);
      const result = await this.options.db.query<RecheckRow>(RECHECK_SQL, [
        chunk.map((c) => c.pageId),
        chunk.map((c) => c.userId),
      ]);
      for (const row of result.rows) rows.set(pairKey(row.page_id, row.user_id), row);
    }
    return rows;
  }

  private apply(session: Session, rows: Map<string, RecheckRow>, checkedAt: number): void {
    if (session.closed) return;
    const verdict = verdictFor(session, rows.get(pairKey(session.pageId, session.userId)));
    if (verdict === null) {
      session.verifiedAtMs = Math.max(session.verifiedAtMs, checkedAt);
      return;
    }
    this.options.registry.close(session, verdict);
  }

  private withTimeout<T>(promise: Promise<T>): Promise<T> {
    return new Promise<T>((resolve, reject) => {
      const timer = setTimeout(() => {
        reject(new Error("authorisation re-check timed out"));
      }, this.timeoutMs);
      promise.then(
        (value) => {
          clearTimeout(timer);
          resolve(value);
        },
        (error: unknown) => {
          clearTimeout(timer);
          reject(error instanceof Error ? error : new Error("re-check failed"));
        },
      );
    });
  }
}

const pairKey = (pageId: string, userId: string): string => `${pageId}:${userId}`;

function verdictFor(session: Session, row: RecheckRow | undefined): CloseCategory | null {
  if (row === undefined || row.page_workspace_id === null) return "page_unavailable";
  if (row.page_workspace_id !== session.workspaceId) return "page_unavailable";
  if (row.archived === true) return "page_archived";
  if (row.role === null) return "membership_removed";
  if (row.role !== session.role) return "role_changed";
  return null;
}
