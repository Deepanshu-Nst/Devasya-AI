"use client";

import { useEffect, useRef, type JSX } from "react";
import type { CollabSession } from "./collab-session";
import { EditorSkeleton } from "./editor-skeleton";
import { EditorSurface } from "./editor-surface";
import styles from "./editor.module.css";
import { PresenceAvatars } from "./presence-avatars";
import { SyncStatus } from "./sync-status";
import { deriveSyncState, isEditable } from "./sync-state";
import { useCollabSession, usePresence, useSyncSnapshot } from "./use-collab-session";
import type { PageEditorProps } from "./types";

function ErrorState({ title, text }: { title: string; text: string }): JSX.Element {
  return (
    <div className={styles.errorBox} role="alert">
      <p className={styles.errorTitle}>{title}</p>
      <p className={styles.errorText}>{text}</p>
    </div>
  );
}

function Connected({
  session,
  props,
}: {
  session: CollabSession;
  props: PageEditorProps;
}): JSX.Element {
  const snapshot = useSyncSnapshot(session);
  const people = usePresence(session);
  const state = deriveSyncState(snapshot);
  const editable = isEditable({ canEdit: props.canEdit, snapshot });
  const readOnly = snapshot.readOnly || !props.canEdit;
  const external = props.onStatusChange !== undefined;
  const onStatusChange = useRef(props.onStatusChange);
  useEffect(() => {
    onStatusChange.current = props.onStatusChange;
  });
  useEffect(() => {
    onStatusChange.current?.({ sync: state, readOnly, people });
  }, [state, readOnly, people]);

  useEffect(() => {
    const onBeforeUnload = (event: BeforeUnloadEvent): void => {
      if (session.hasUnsyncedChanges()) {
        event.preventDefault();
        event.returnValue = "";
      }
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => window.removeEventListener("beforeunload", onBeforeUnload);
  }, [session]);

  return (
    <div className={styles.root} data-testid="page-editor" data-editable={editable}>
      <div className={external ? styles.toolbarHidden : styles.toolbar}>
        <SyncStatus state={state} announce={!external} />
        {readOnly ? (
          <span
            className={styles.status}
            data-testid="read-only-note"
            aria-hidden={external || undefined}
          >
            View only
          </span>
        ) : null}
        {external ? null : <PresenceAvatars users={people} />}
      </div>
      {state === "error" ? (
        <ErrorState
          title="No access"
          text="You do not have access to this page, or your session expired."
        />
      ) : snapshot.synced ? (
        <EditorSurface
          session={session}
          userId={props.user.id}
          userName={props.user.name}
          editable={editable}
        />
      ) : (
        <EditorSkeleton />
      )}
    </div>
  );
}

/** Real editor implementation. Keyed by document name so no state crosses pages. */
function PageEditorInner(props: PageEditorProps): JSX.Element {
  const { session, error } = useCollabSession({
    workspaceId: props.workspaceId,
    pageId: props.pageId,
    documentName: props.documentName,
    collabUrl: props.collabUrl,
    user: props.user,
    getAccessToken: props.getAccessToken,
    ...(props.onAccessChange ? { onAccessChange: props.onAccessChange } : {}),
  });
  if (error) {
    return <ErrorState title="Cannot open this page" text="The page address is not valid." />;
  }
  if (!session) {
    return (
      <div className={styles.root} data-testid="page-editor" data-editable={false}>
        <EditorSkeleton />
      </div>
    );
  }
  return <Connected session={session} props={props} />;
}

export function PageEditorImpl(props: PageEditorProps): JSX.Element {
  return <PageEditorInner key={props.documentName} {...props} />;
}
