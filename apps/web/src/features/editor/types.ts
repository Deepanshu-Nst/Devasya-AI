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
}
