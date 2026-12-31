import type { PresenceUser } from "./presence";
import type { SyncState } from "./sync-state";

/** What the editor reports to a host that shows sync status and presence itself. */
export interface EditorStatus {
  sync: SyncState;
  /** The user cannot edit (page permission or a read-only server scope). */
  readOnly: boolean;
  /** Other people on the page. */
  people: PresenceUser[];
}

export interface PageEditorProps {
  workspaceId: string;
  pageId: string;
  /** From PageDetail.document_name. */
  documentName: string;
  /** From PageDetail.can_edit; the collab server enforces it too. */
  canEdit: boolean;
  user: { id: string; name: string; avatarUrl?: string | null };
  /** env.NEXT_PUBLIC_COLLAB_URL */
  collabUrl: string;
  /** Current Supabase access token. */
  getAccessToken: () => Promise<string>;
  /** Server access differs from the rendered page (denied or read-only): refetch. */
  onAccessChange?: (change: "denied" | "readonly") => void;
  /**
   * When set, the host shows sync status and presence in its own chrome. The editor keeps
   * its status elements for assistive tech and tests, visually hidden and not announced.
   */
  onStatusChange?: (status: EditorStatus) => void;
}
