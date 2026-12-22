import type { Logger } from "../logger.js";
import {
  CLOSE_CODE,
  CLOSE_REASON,
  SOCKET_CLOSE_REASON,
  type CloseCategory,
  type LiveConnection,
  type Session,
  type SessionInit,
} from "./types.js";

/** setTimeout cannot exceed a signed 32-bit millisecond count. */
const MAX_TIMER_MS = 2_147_483_647;

const sessionKey = (socketId: string, documentName: string): string =>
  `${socketId}\u0000${documentName}`;
const memberKey = (workspaceId: string, userId: string): string => `${workspaceId}:${userId}`;

export interface RegistryOptions {
  logger: Logger;
  now?: () => number;
}

/**
 * Live connections indexed by key (socket+document), member (workspace+user) and page.
 * Owns the lease timers. Closing is idempotent: a session closes once, is removed from
 * every index and its timer cleared at that moment, so repeated notifications are no-ops.
 */
export class SessionRegistry {
  private readonly sessions = new Map<string, Session>();
  private readonly byMember = new Map<string, Set<Session>>();
  private readonly byPage = new Map<string, Set<Session>>();
  private readonly byConnection = new WeakMap<LiveConnection, Session>();
  private readonly timers = new Map<Session, NodeJS.Timeout>();
  /** Connections closed by this layer. Queued messages from them must be rejected. */
  private readonly revoked = new WeakSet<LiveConnection>();
  private readonly closedCounts: Partial<Record<CloseCategory, number>> = {};
  private readonly now: () => number;
  private readonly logger: Logger;

  constructor(options: RegistryOptions) {
    this.logger = options.logger;
    this.now = options.now ?? Date.now;
  }

  get size(): number {
    return this.sessions.size;
  }

  closedTotals(): Partial<Record<CloseCategory, number>> {
    return { ...this.closedCounts };
  }

  /** Live (not yet closed) sessions. */
  live(): Session[] {
    return [...this.sessions.values()];
  }

  isRevoked(connection: LiveConnection): boolean {
    return this.revoked.has(connection);
  }

  sessionOf(connection: LiveConnection): Session | undefined {
    return this.byConnection.get(connection);
  }

  register(init: SessionInit): Session {
    const key = sessionKey(init.socketId, init.documentName);
    const previous = this.sessions.get(key);
    if (previous !== undefined) this.forget(previous);
    const session: Session = { ...init, closed: false };
    this.sessions.set(key, session);
    add(this.byMember, memberKey(init.workspaceId, init.userId), session);
    add(this.byPage, init.pageId, session);
    this.byConnection.set(init.connection, session);
    this.armLease(session);
    return session;
  }

  /** Called when Hocuspocus reports the connection gone. A no-op after a server-side close. */
  unregister(socketId: string, documentName: string): void {
    const session = this.sessions.get(sessionKey(socketId, documentName));
    if (session !== undefined) this.forget(session);
  }

  close(session: Session, category: CloseCategory): boolean {
    if (session.closed) return false;
    this.forget(session);
    session.closed = true;
    this.revokeConnection(session.connection);
    this.closedCounts[category] = (this.closedCounts[category] ?? 0) + 1;
    this.logger.info("connection closed by access control", {
      socketId: session.socketId,
      documentName: session.documentName,
      userId: session.userId,
      workspaceId: session.workspaceId,
      reason: category,
    });
    return true;
  }

  /** Closes a connection that may not be registered yet (message guard). */
  closeConnection(connection: LiveConnection, category: CloseCategory): void {
    const session = this.byConnection.get(connection);
    if (session !== undefined) {
      this.close(session, category);
      return;
    }
    if (this.revoked.has(connection)) return;
    this.closedCounts[category] = (this.closedCounts[category] ?? 0) + 1;
    this.revokeConnection(connection);
  }

  closeMember(workspaceId: string, userId: string, category: CloseCategory): number {
    return this.closeAll(this.byMember.get(memberKey(workspaceId, userId)), category);
  }

  closePage(pageId: string, category: CloseCategory): number {
    return this.closeAll(this.byPage.get(pageId), category);
  }

  /** Clears every timer and index. Does not close sockets (the server does that). */
  dispose(): void {
    for (const timer of this.timers.values()) clearTimeout(timer);
    this.timers.clear();
    this.sessions.clear();
    this.byMember.clear();
    this.byPage.clear();
  }

  private closeAll(set: Set<Session> | undefined, category: CloseCategory): number {
    if (set === undefined) return 0;
    let closed = 0;
    for (const session of [...set]) if (this.close(session, category)) closed += 1;
    return closed;
  }

  /** Detach the document connection (no further updates), then drop the socket. */
  private revokeConnection(connection: LiveConnection): void {
    this.revoked.add(connection);
    try {
      connection.close({ code: CLOSE_CODE, reason: CLOSE_REASON });
    } catch {
      // The connection is already revoked; a failing close must not stop the others.
    }
    try {
      connection.webSocket.close(CLOSE_CODE, SOCKET_CLOSE_REASON);
    } catch {
      // Socket already closing.
    }
  }

  private forget(session: Session): void {
    const timer = this.timers.get(session);
    if (timer !== undefined) clearTimeout(timer);
    this.timers.delete(session);
    const key = sessionKey(session.socketId, session.documentName);
    if (this.sessions.get(key) === session) this.sessions.delete(key);
    remove(this.byMember, memberKey(session.workspaceId, session.userId), session);
    remove(this.byPage, session.pageId, session);
    this.byConnection.delete(session.connection);
  }

  private armLease(session: Session): void {
    const remaining = session.expiresAtMs - this.now();
    if (remaining <= 0) {
      this.close(session, "token_expired");
      return;
    }
    const timer = setTimeout(
      () => {
        this.timers.delete(session);
        this.armLease(session);
      },
      Math.min(remaining, MAX_TIMER_MS),
    );
    timer.unref();
    this.timers.set(session, timer);
  }
}

function add(map: Map<string, Set<Session>>, key: string, session: Session): void {
  const set = map.get(key);
  if (set === undefined) map.set(key, new Set([session]));
  else set.add(session);
}

function remove(map: Map<string, Set<Session>>, key: string, session: Session): void {
  const set = map.get(key);
  if (set === undefined) return;
  set.delete(session);
  if (set.size === 0) map.delete(key);
}
