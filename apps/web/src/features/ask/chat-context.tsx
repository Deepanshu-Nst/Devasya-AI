"use client";

import { createContext, useContext } from "react";

import type { Artifact } from "./artifacts";

/**
 * What the chat surface offers to the messages inside it: filling the composer (selection
 * toolbar, "Ask about my edits") and opening an artifact in the canvas. Null outside the
 * chat (for example in tests or other pages that render messages), where these actions are
 * simply not offered.
 */
export interface ChatSurfaceActions {
  /** Puts text in the composer (after anything already typed) and focuses it. */
  fillComposer: (text: string) => void;
  openArtifact: (artifact: Artifact) => void;
  /** The artifact open in the canvas, if any. */
  openArtifactId: string | null;
}

export const ChatSurfaceContext = createContext<ChatSurfaceActions | null>(null);

export function useChatSurface(): ChatSurfaceActions | null {
  return useContext(ChatSurfaceContext);
}

/** The composer text after adding `text`: replaces an empty draft, else follows it. */
export function appendToDraft(draft: string, text: string): string {
  return draft.trim() ? `${draft.trimEnd()}\n\n${text}` : text;
}
