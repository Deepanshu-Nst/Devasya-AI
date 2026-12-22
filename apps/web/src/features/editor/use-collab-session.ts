"use client";

import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import {
  createCollabSession,
  type CollabSession,
  type CollabSessionOptions,
} from "./collab-session";
import type { PresenceUser } from "./presence";
import type { SyncSnapshot } from "./sync-state";

export interface SessionResult {
  session: CollabSession | null;
  error: string | null;
}

/**
 * Owns the Y.Doc, persistence and provider for one page. Created in an effect so React
 * StrictMode's mount/unmount/mount cycle never leaves a destroyed session in use.
 */
export function useCollabSession(options: CollabSessionOptions): SessionResult {
  const [result, setResult] = useState<SessionResult>({ session: null, error: null });
  const { workspaceId, pageId, documentName, collabUrl, user, getAccessToken, onAccessChange } =
    options;
  const tokenRef = useRef(getAccessToken);
  useEffect(() => {
    tokenRef.current = getAccessToken;
  }, [getAccessToken]);
  const accessRef = useRef(onAccessChange);
  useEffect(() => {
    accessRef.current = onAccessChange;
  }, [onAccessChange]);
  const userId = user.id;
  const userName = user.name;

  useEffect(() => {
    let session: CollabSession | null = null;
    try {
      session = createCollabSession({
        workspaceId,
        pageId,
        documentName,
        collabUrl,
        user: { id: userId, name: userName },
        getAccessToken: () => tokenRef.current(),
        onAccessChange: (change) => accessRef.current?.(change),
      });
      setResult({ session, error: null });
    } catch (error) {
      setResult({
        session: null,
        error: error instanceof Error ? error.message : "Could not open the editor",
      });
    }
    return () => {
      session?.destroy();
      setResult({ session: null, error: null });
    };
  }, [workspaceId, pageId, documentName, collabUrl, userId, userName]);

  return result;
}

const NO_PRESENCE: PresenceUser[] = [];

export function useSyncSnapshot(session: CollabSession): SyncSnapshot {
  return useSyncExternalStore(session.subscribe, session.getSnapshot, session.getSnapshot);
}

export function usePresence(session: CollabSession): PresenceUser[] {
  return useSyncExternalStore(session.subscribe, session.getPresence, () => NO_PRESENCE);
}
