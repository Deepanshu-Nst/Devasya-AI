/**
 * Editor and collaboration boundary (planned M2).
 *
 * Nothing in this file talks to BlockNote, Yjs or Hocuspocus. It only fixes the
 * shapes the rest of the app may depend on, so the editor can be added later
 * behind these interfaces without touching routes or the shell.
 * See README.md in this folder.
 */

/** Connection state of the realtime collaboration channel. */
export type CollabStatus = "disconnected" | "connecting" | "connected" | "error";

export interface CollabConfig {
  /** Hocuspocus WebSocket URL, from NEXT_PUBLIC_COLLAB_URL (ws:// or wss://). */
  url: string;
  /** Yjs document name; one per page. */
  documentName: string;
  /** Supabase access token, verified by the collab server in onAuthenticate. */
  getAccessToken: () => Promise<string>;
}

export interface CollabUser {
  id: string;
  name: string;
  /** CSS color used for the remote cursor. */
  color: string;
}

export interface CollabSession {
  readonly status: CollabStatus;
  onStatusChange(listener: (status: CollabStatus) => void): () => void;
  destroy(): void;
}

/** Opaque serialised editor content (BlockNote blocks as JSON). */
export type EditorContent = readonly unknown[];

export interface EditorHandle {
  focus(): void;
  getContent(): EditorContent;
}

export interface EditorProps {
  pageId: string;
  /** Present when realtime collaboration is enabled for this page. */
  collab?: CollabSession;
  user?: CollabUser;
  readOnly?: boolean;
  onReady?: (handle: EditorHandle) => void;
}

/** Creates a collaboration session. Implemented in M2 with Yjs + HocuspocusProvider. */
export type CreateCollabSession = (config: CollabConfig, user: CollabUser) => CollabSession;
