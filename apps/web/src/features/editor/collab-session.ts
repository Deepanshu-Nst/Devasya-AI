import { HocuspocusProvider } from "@hocuspocus/provider";
import { IndexeddbPersistence } from "y-indexeddb";
import * as Y from "yjs";
import { isValidDocumentName } from "./document-name";
import { offlineDbName, registerOfflineDb } from "./offline-cache";
import { derivePresence, type PresenceUser } from "./presence";
import {
  INITIAL_SYNC_SNAPSHOT,
  isPermissionDeniedReason,
  reduceSyncSnapshot,
  type SyncEvent,
  type SyncSnapshot,
} from "./sync-state";
import { colorForUserId } from "./user-color";

export const FRAGMENT_NAME = "document-store";

export interface CollabSessionOptions {
  workspaceId: string;
  pageId: string;
  documentName: string;
  collabUrl: string;
  user: { id: string; name: string };
  getAccessToken: () => Promise<string>;
  /**
   * The server's view of access differs from what the page was rendered with: the
   * connection was denied, or it was authenticated read-only. Callers should refetch.
   */
  onAccessChange?: (change: "denied" | "readonly") => void;
}

export interface CollabSession {
  readonly doc: Y.Doc;
  readonly provider: HocuspocusProvider;
  readonly userColor: string;
  getSnapshot(): SyncSnapshot;
  getPresence(): PresenceUser[];
  subscribe(listener: () => void): () => void;
  hasUnsyncedChanges(): boolean;
  destroy(): void;
}

/** Token getter that rejects once the session is torn down. */
export function abortableToken(
  getAccessToken: () => Promise<string>,
  signal: AbortSignal,
): () => Promise<string> {
  return () =>
    new Promise<string>((resolve, reject) => {
      if (signal.aborted) {
        reject(new Error("Token request aborted"));
        return;
      }
      const onAbort = (): void => reject(new Error("Token request aborted"));
      signal.addEventListener("abort", onAbort, { once: true });
      getAccessToken().then(
        (token) => {
          signal.removeEventListener("abort", onAbort);
          resolve(token);
        },
        (error: unknown) => {
          signal.removeEventListener("abort", onAbort);
          reject(error instanceof Error ? error : new Error("Token request failed"));
        },
      );
    });
}

export function createCollabSession(options: CollabSessionOptions): CollabSession {
  const { workspaceId, pageId, documentName, user } = options;
  if (!isValidDocumentName(documentName, workspaceId, pageId)) {
    throw new Error("Invalid document name");
  }

  const doc = new Y.Doc();
  const dbName = offlineDbName(user.id, workspaceId, pageId);
  registerOfflineDb(dbName);
  // Attached to the doc before the provider exists so local state loads first.
  const persistence = new IndexeddbPersistence(dbName, doc);

  const abort = new AbortController();
  const userColor = colorForUserId(user.id);
  let snapshot: SyncSnapshot = {
    ...INITIAL_SYNC_SNAPSHOT,
    online: typeof navigator === "undefined" ? true : navigator.onLine,
  };
  let presence: PresenceUser[] = [];
  const listeners = new Set<() => void>();
  const notify = (): void => listeners.forEach((l) => l());
  const dispatch = (event: SyncEvent): void => {
    const next = reduceSyncSnapshot(snapshot, event);
    if (next === snapshot) return;
    snapshot = next;
    notify();
  };

  const provider = new HocuspocusProvider({
    url: options.collabUrl,
    name: documentName,
    document: doc,
    token: abortableToken(options.getAccessToken, abort.signal),
    onStatus: ({ status }) => dispatch({ type: "status", status }),
    onAuthenticated: ({ scope }) => {
      dispatch({ type: "authenticated", scope });
      if (scope === "readonly") options.onAccessChange?.("readonly");
    },
    onAuthenticationFailed: () => {
      dispatch({ type: "authenticationFailed" });
      options.onAccessChange?.("denied");
    },
    onSynced: ({ state }) => dispatch({ type: "synced", state }),
    onUnsyncedChanges: ({ number }) => dispatch({ type: "unsynced", count: number }),
    onClose: ({ event }) => {
      dispatch({ type: "close", reason: event.reason });
      if (isPermissionDeniedReason(event.reason)) options.onAccessChange?.("denied");
    },
  });

  const awareness = provider.awareness;
  awareness?.setLocalStateField("user", { id: user.id, name: user.name, color: userColor });
  const onAwareness = (): void => {
    if (!awareness) return;
    presence = derivePresence(awareness, user.id);
    notify();
  };
  awareness?.on("change", onAwareness);

  const onOnline = (): void => dispatch({ type: "online", online: true });
  const onOffline = (): void => dispatch({ type: "online", online: false });
  window.addEventListener("online", onOnline);
  window.addEventListener("offline", onOffline);

  let destroyed = false;
  return {
    doc,
    provider,
    userColor,
    getSnapshot: () => snapshot,
    getPresence: () => presence,
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    hasUnsyncedChanges: () => provider.hasUnsyncedChanges,
    destroy() {
      if (destroyed) return;
      destroyed = true;
      abort.abort();
      window.removeEventListener("online", onOnline);
      window.removeEventListener("offline", onOffline);
      awareness?.off("change", onAwareness);
      listeners.clear();
      provider.destroy();
      void persistence.destroy();
      doc.destroy();
    },
  };
}
