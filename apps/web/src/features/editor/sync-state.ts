export type SyncState =
  "connecting" | "connected" | "saving" | "synced" | "reconnecting" | "offline" | "error";

export type SocketStatus = "connecting" | "connected" | "disconnected";

export interface SyncSnapshot {
  online: boolean;
  socket: SocketStatus;
  authenticated: boolean;
  /** Provider completed its first handshake (latched per session). */
  synced: boolean;
  /** Socket has been connected at least once in this session. */
  everConnected: boolean;
  unsyncedChanges: number;
  /** Set on authenticationFailed or a permission-denied close. */
  denied: boolean;
  /** The server granted this connection read-only access (authentication scope). */
  readOnly: boolean;
}

export const INITIAL_SYNC_SNAPSHOT: SyncSnapshot = {
  online: true,
  socket: "connecting",
  authenticated: false,
  synced: false,
  everConnected: false,
  unsyncedChanges: 0,
  denied: false,
  readOnly: false,
};

export type SyncEvent =
  | { type: "status"; status: SocketStatus }
  | { type: "authenticated"; scope?: "read-write" | "readonly" }
  | { type: "authenticationFailed" }
  | { type: "synced"; state: boolean }
  | { type: "unsynced"; count: number }
  | { type: "online"; online: boolean }
  | { type: "close"; reason?: string };

export function isPermissionDeniedReason(reason: string | undefined): boolean {
  return reason === "permission-denied" || reason === "Unauthorized";
}

export function reduceSyncSnapshot(snapshot: SyncSnapshot, event: SyncEvent): SyncSnapshot {
  switch (event.type) {
    case "status":
      return {
        ...snapshot,
        socket: event.status,
        everConnected: snapshot.everConnected || event.status === "connected",
        authenticated: event.status === "connected" ? snapshot.authenticated : false,
      };
    case "authenticated":
      return {
        ...snapshot,
        authenticated: true,
        denied: false,
        // Every (re)authentication replaces the scope: the server decides, never the client.
        readOnly: event.scope === "readonly",
      };
    case "authenticationFailed":
      return { ...snapshot, authenticated: false, denied: true };
    case "synced":
      return { ...snapshot, synced: snapshot.synced || event.state };
    case "unsynced":
      return { ...snapshot, unsyncedChanges: Math.max(0, event.count) };
    case "online":
      return { ...snapshot, online: event.online };
    case "close":
      return isPermissionDeniedReason(event.reason) ? { ...snapshot, denied: true } : snapshot;
  }
}

/** Pure mapping from provider facts to the status shown to the user. */
export function deriveSyncState(s: SyncSnapshot): SyncState {
  if (s.denied) return "error";
  if (!s.online) return "offline";
  if (s.socket === "disconnected") {
    if (s.unsyncedChanges > 0) return "offline";
    return s.everConnected ? "reconnecting" : "connecting";
  }
  if (s.socket === "connecting") return s.everConnected ? "reconnecting" : "connecting";
  if (!s.authenticated) return "connecting";
  if (!s.synced) return "connected";
  return s.unsyncedChanges > 0 ? "saving" : "synced";
}

export interface EditableInput {
  canEdit: boolean;
  snapshot: SyncSnapshot;
}

/**
 * Editing opens only after the provider authenticated and synced once. After that it
 * stays open through disconnects so offline edits are kept in the Yjs document.
 */
export function isEditable({ canEdit, snapshot }: EditableInput): boolean {
  return (
    canEdit && !snapshot.denied && !snapshot.readOnly && snapshot.synced && snapshot.everConnected
  );
}
