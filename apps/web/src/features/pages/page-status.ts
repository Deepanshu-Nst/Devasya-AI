import { SYNC_LABELS } from "../editor/sync-status";
import type { EditorStatus } from "../editor/types";
import type { SaveState } from "./use-debounced-title";

export type StatusTone = "idle" | "busy" | "ok" | "warn" | "error";

export interface PageStatus {
  label: string;
  tone: StatusTone;
}

const TITLE_ERROR = "Could not save the title. Keep typing to retry.";

/**
 * The page's one save indicator: the title autosave and the document sync merged.
 * Problems come first, then work in progress. A saved title reads "Saved" even while
 * the document is still connecting, so a title edit is confirmed at once.
 */
export function pageStatus(input: {
  title: SaveState;
  canEdit: boolean;
  editor: EditorStatus | null;
}): PageStatus {
  const { title, canEdit, editor } = input;
  const sync = editor?.sync ?? null;
  if (sync === "error") return { label: SYNC_LABELS.error, tone: "error" };
  if (title === "error") return { label: TITLE_ERROR, tone: "error" };
  if (sync === "offline") return { label: "Offline, changes kept on this device", tone: "warn" };
  if (sync === "reconnecting") return { label: SYNC_LABELS.reconnecting, tone: "warn" };
  if (title === "pending" || title === "saving") return { label: "Saving…", tone: "busy" };
  if (sync === "saving") return { label: SYNC_LABELS.saving, tone: "busy" };
  if (!canEdit || editor?.readOnly) return { label: "View only", tone: "idle" };
  if (title === "saved") return { label: "Saved", tone: "ok" };
  if (sync === "connecting" || sync === "connected") return { label: "Connecting…", tone: "busy" };
  if (sync === "synced") return { label: "Saved", tone: "ok" };
  return { label: "", tone: "idle" };
}
