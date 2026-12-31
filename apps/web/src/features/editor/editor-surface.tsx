"use client";

import "@blocknote/core/fonts/inter.css";
import "@blocknote/mantine/style.css";
import { withCollaboration } from "@blocknote/core/yjs";
import { BlockNoteView } from "@blocknote/mantine";
import { useCreateBlockNote } from "@blocknote/react";
import { MantineProvider } from "@mantine/core";
import { useTheme } from "next-themes";
import { useEffect, useRef, useState, type JSX } from "react";

import { readCspNonce } from "@/lib/csp-nonce";

import type { CollabSession } from "./collab-session";
import { EDITOR_LABEL, observeEditorA11y } from "./editor-a11y";
import { FRAGMENT_NAME } from "./collab-session";
import styles from "./editor.module.css";

interface EditorSurfaceProps {
  session: CollabSession;
  userName: string;
  userId: string;
  editable: boolean;
}

/** BlockNote bound to the session's Y.Doc. The Yjs document is the only content state. */
export function EditorSurface({
  session,
  userName,
  userId,
  editable,
}: EditorSurfaceProps): JSX.Element {
  const { resolvedTheme } = useTheme();
  // Mantine, Tiptap and BlockNote's placeholder plugin inject <style> elements at runtime;
  // under the strict CSP they need the per-request nonce. BlockNoteView reuses an outer
  // MantineProvider when one exists, so the provider below (same settings BlockNote would
  // use) only adds the nonce; Tiptap and the placeholder plugin read `injectNonce`.
  const [styleNonce] = useState(readCspNonce);
  const editor = useCreateBlockNote(
    {
      ...withCollaboration({
        collaboration: {
          provider: { awareness: session.provider.awareness ?? undefined },
          fragment: session.doc.getXmlFragment(FRAGMENT_NAME),
          user: { id: userId, name: userName, color: session.userColor },
          showCursorLabels: "activity",
        },
      }),
      _tiptapOptions: { injectNonce: styleNonce },
      placeholders: {
        default: "Type “/” for commands",
        emptyDocument: "Start writing, or type “/” for headings, lists and more",
        checkListItem: "To-do",
      },
      // BlockNote gives the editable element role="textbox"; name it (axe aria-input-field-name).
      domAttributes: { editor: { "aria-label": EDITOR_LABEL } },
    },
    [session, styleNonce],
  );
  // Check-list checkboxes are rendered by BlockNote without a label (axe `label`).
  const wrapper = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const root = wrapper.current;
    return root ? observeEditorA11y(root) : undefined;
  }, [editor]);
  return (
    <div ref={wrapper}>
      <MantineProvider
        withCssVariables={false}
        getRootElement={() => undefined}
        getStyleNonce={() => styleNonce ?? ""}
      >
        <BlockNoteView
          editor={editor}
          editable={editable}
          theme={resolvedTheme === "dark" ? "dark" : "light"}
          className={styles.editor}
        />
      </MantineProvider>
    </div>
  );
}
