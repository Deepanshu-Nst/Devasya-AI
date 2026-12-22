import type { JSX } from "react";
import styles from "./editor.module.css";
import type { SyncState } from "./sync-state";

export const SYNC_LABELS: Record<SyncState, string> = {
  connecting: "Connecting…",
  connected: "Connected, syncing…",
  saving: "Saving…",
  synced: "All changes saved",
  reconnecting: "Reconnecting…",
  offline: "Offline. Changes are kept on this device",
  error: "No access",
};

export function SyncStatus({ state }: { state: SyncState }): JSX.Element {
  return (
    <div className={styles.status} role="status" aria-live="polite" data-sync-state={state}>
      <span className={styles.dot} aria-hidden="true" />
      <span>{SYNC_LABELS[state]}</span>
    </div>
  );
}
