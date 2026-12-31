import { AuthenticationError } from "../jwt.js";
import type { AuthenticatedGrant } from "../auth.js";
import type { Queryable } from "../db.js";
import type { Logger } from "../logger.js";
import {
  AccessListener,
  createPgListenerClientFactory,
  type ListenerClientFactory,
} from "./listener.js";
import { AccessRechecker } from "./recheck.js";
import { SessionRegistry } from "./registry.js";
import type { AccessEvent, AccessStatus, LiveConnection, Session } from "./types.js";

export { SessionRegistry } from "./registry.js";
export { AccessListener, parseAccessEvent } from "./listener.js";
export type { ListenerClient, ListenerClientFactory } from "./listener.js";
export { AccessRechecker } from "./recheck.js";
export type { AccessEvent, AccessStatus, CloseCategory, Session } from "./types.js";

export interface AccessControlOptions {
  logger: Logger;
  /** Pool for re-checks. null: leases only (no database, no sweep, no listener). */
  db: Queryable | null;
  recheckMs: number;
  maxStalenessMs: number;
  /** Dedicated listener connection factory. undefined or null: listener disabled. */
  listenerFactory?: ListenerClientFactory | null;
  /** Convenience for production wiring: build the pg.Client factory from a URL. */
  listenerUrl?: string;
  now?: () => number;
  listenerBaseDelayMs?: number;
  listenerMaxDelayMs?: number;
  random?: () => number;
}

/** Everything that keeps authorisation true for the life of a connection. */
export class AccessControl {
  readonly registry: SessionRegistry;
  readonly rechecker: AccessRechecker | null;
  readonly listener: AccessListener | null;
  private sweepTimer: NodeJS.Timeout | null = null;
  private stalenessTimer: NodeJS.Timeout | null = null;
  private readonly now: () => number;

  constructor(private readonly options: AccessControlOptions) {
    this.now = options.now ?? Date.now;
    this.registry = new SessionRegistry({ logger: options.logger, now: this.now });
    this.rechecker =
      options.db === null
        ? null
        : new AccessRechecker({
            db: options.db,
            registry: this.registry,
            logger: options.logger,
            maxStalenessMs: options.maxStalenessMs,
            now: this.now,
          });
    const factory =
      options.listenerFactory ??
      (options.listenerUrl === undefined
        ? null
        : createPgListenerClientFactory(options.listenerUrl));
    this.listener =
      factory === null || this.rechecker === null
        ? null
        : new AccessListener({
            factory,
            logger: options.logger,
            onEvent: (event) => {
              this.handleEvent(event);
            },
            onListening: () => {
              // Notifications sent while the listener was down are lost: re-check everything.
              void this.rechecker?.sweep();
            },
            ...(options.listenerBaseDelayMs === undefined
              ? {}
              : { baseDelayMs: options.listenerBaseDelayMs }),
            ...(options.listenerMaxDelayMs === undefined
              ? {}
              : { maxDelayMs: options.listenerMaxDelayMs }),
            ...(options.random === undefined ? {} : { random: options.random }),
          });
  }

  start(): void {
    if (this.sweepTimer !== null) return;
    const rechecker = this.rechecker;
    if (rechecker !== null) {
      this.sweepTimer = setInterval(() => {
        void rechecker.sweep();
      }, this.options.recheckMs);
      this.sweepTimer.unref();
      const stalenessMs = Math.max(
        250,
        Math.min(this.options.recheckMs, Math.floor(this.options.maxStalenessMs / 4)),
      );
      this.stalenessTimer = setInterval(() => {
        rechecker.enforceStaleness();
      }, stalenessMs);
      this.stalenessTimer.unref();
    }
    this.listener?.start();
  }

  /** Clears timers, listener and registry. Safe to call repeatedly. */
  async stop(): Promise<void> {
    if (this.sweepTimer !== null) clearInterval(this.sweepTimer);
    if (this.stalenessTimer !== null) clearInterval(this.stalenessTimer);
    this.sweepTimer = null;
    this.stalenessTimer = null;
    await this.listener?.stop();
    this.registry.dispose();
  }

  /**
   * Registers a connection after Hocuspocus established it and starts its lease. A change
   * committed between authentication and now is caught by an immediate re-check.
   */
  async register(
    connection: LiveConnection,
    socketId: string,
    documentName: string,
    grant: AuthenticatedGrant,
  ): Promise<Session> {
    const session = this.registry.register({
      socketId,
      documentName,
      userId: grant.userId,
      workspaceId: grant.workspaceId,
      pageId: grant.pageId,
      role: grant.role,
      expiresAtMs: grant.expiresAtMs,
      verifiedAtMs: grant.authorizedAtMs,
      connection,
    });
    await this.rechecker?.check([session]);
    return session;
  }

  /**
   * Second guard in `beforeHandleMessage`: nothing is applied after the lease ended or
   * after this layer closed the connection. Throws to make Hocuspocus drop the message.
   */
  guardMessage(connection: LiveConnection, context: unknown): void {
    if (this.registry.isRevoked(connection)) throw new AuthenticationError("not_authorised");
    const expiresAtMs = (context as Partial<AuthenticatedGrant> | undefined)?.expiresAtMs;
    if (typeof expiresAtMs !== "number" || expiresAtMs <= this.now()) {
      this.registry.closeConnection(connection, "token_expired");
      throw new AuthenticationError("token_expired");
    }
  }

  disconnected(socketId: string, documentName: string): void {
    this.registry.unregister(socketId, documentName);
  }

  status(): AccessStatus {
    return {
      sessions: this.registry.size,
      listener: this.listener?.status() ?? { state: "disabled", connects: 0, failures: 0 },
      sweep: {
        lastSuccessAt: iso(this.rechecker?.lastSuccessAt ?? null),
        lastFailureAt: iso(this.rechecker?.lastFailureAt ?? null),
      },
      closed: this.registry.closedTotals(),
    };
  }

  /** Re-check everything now (tests, operators). */
  sweep(): Promise<void> {
    return this.rechecker?.sweep() ?? Promise.resolve();
  }

  private handleEvent(event: AccessEvent | null): void {
    if (event === null) {
      this.options.logger.warn("access notification ignored", { reason: "malformed" });
      // Unknown change: do not guess, re-check every live connection.
      void this.rechecker?.sweep();
      return;
    }
    if (event.type === "membership") {
      this.registry.closeMember(
        event.workspaceId,
        event.userId,
        event.op === "delete" ? "membership_removed" : "role_changed",
      );
    } else {
      this.registry.closePage(event.pageId, "page_archived");
    }
  }
}

const iso = (ms: number | null): string | null => (ms === null ? null : new Date(ms).toISOString());

export type { ListenerStatus } from "./types.js";
