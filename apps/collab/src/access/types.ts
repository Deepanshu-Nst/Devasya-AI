import type { Role } from "../authorization.js";

/** Why the access layer closed a connection. Logged and counted; never sent to clients. */
export type CloseCategory =
  | "token_expired"
  | "membership_removed"
  | "role_changed"
  | "page_archived"
  | "page_unavailable"
  | "authz_stale"
  | "invalid_session";

/** Generic close sent to clients (contract: permission-denied / Unauthorized). */
export const CLOSE_CODE = 4401;
export const CLOSE_REASON = "permission-denied";
export const SOCKET_CLOSE_REASON = "Unauthorized";

/** The part of a Hocuspocus `Connection` the access layer uses. */
export interface LiveConnection {
  close(event?: { code: number; reason: string }): void;
  webSocket: { close(code?: number, reason?: string): void };
}

export interface SessionInit {
  socketId: string;
  documentName: string;
  userId: string;
  workspaceId: string;
  pageId: string;
  role: Role;
  /** Lease end (token `exp`) in epoch milliseconds. */
  expiresAtMs: number;
  /** When authorisation was last confirmed against the database. */
  verifiedAtMs: number;
  connection: LiveConnection;
}

export interface Session extends SessionInit {
  closed: boolean;
}

/** Notification payloads on channel `devasya_access` (contract section 2). */
export type AccessEvent =
  | { type: "membership"; op: "update" | "delete"; workspaceId: string; userId: string }
  | { type: "page"; op: "archived"; workspaceId: string; pageId: string };

export type ListenerState = "disabled" | "stopped" | "connecting" | "listening" | "backoff";

export interface ListenerStatus {
  state: ListenerState;
  /** Successful (re)connections since start. */
  connects: number;
  /** Failures since start. */
  failures: number;
}

export interface AccessStatus {
  sessions: number;
  listener: ListenerStatus;
  sweep: { lastSuccessAt: string | null; lastFailureAt: string | null };
  closed: Partial<Record<CloseCategory, number>>;
}
