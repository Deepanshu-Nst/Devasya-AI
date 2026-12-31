"use client";

import { MessageSquarePlus, PenLine } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

import { quoteText } from "./artifacts";

/** Text selected in an answer is quoted up to this length. */
export const MAX_SELECTION_CHARS = 1200;

export const SELECTION_PROMPTS = {
  followUp: "Tell me more about this: ",
  rewrite: "Rewrite this to be clearer: ",
} as const;

/** What a selection action puts in the composer: the quote, a blank line, then the prompt. */
export function quotedPrompt(selected: string, prompt: string): string {
  return `${quoteText(selected, MAX_SELECTION_CHARS)}\n\n${prompt}`;
}

interface Shown {
  text: string;
  top: number;
  left: number;
}

/** The answer body around a DOM node (answers carry `data-answer-body`). */
function answerBodyOf(node: Node | null): Element | null {
  const el = node instanceof Element ? node : (node?.parentElement ?? null);
  return el?.closest("[data-answer-body]") ?? null;
}

function readSelection(): Shown | null {
  const selection = typeof window === "undefined" ? null : window.getSelection();
  if (!selection || selection.isCollapsed || selection.rangeCount === 0) return null;
  const text = selection.toString().trim();
  if (!text) return null;
  const body = answerBodyOf(selection.anchorNode);
  if (!body || body !== answerBodyOf(selection.focusNode)) return null;
  const range = selection.getRangeAt(0);
  const rect =
    typeof range.getBoundingClientRect === "function" ? range.getBoundingClientRect() : null;
  return {
    text,
    top: rect ? Math.max(8, rect.top - 44) : 8,
    left: rect ? rect.left + rect.width / 2 : 8,
  };
}

/**
 * A tiny floating toolbar over text selected inside an answer: "Ask follow-up" and
 * "Rewrite this". Each puts the quoted selection and a prompt in the composer. Escape or a
 * click elsewhere dismisses it; after selecting with the keyboard, Tab moves into it.
 */
export function SelectionToolbar({ onQuote }: { onQuote: (text: string) => void }) {
  const [shown, setShown] = useState<Shown | null>(null);
  const toolbar = useRef<HTMLDivElement>(null);

  const update = useCallback(() => {
    // Keep the toolbar while the user is using it.
    if (toolbar.current?.contains(document.activeElement)) return;
    setShown(readSelection());
  }, []);

  useEffect(() => {
    const onUp = () => window.setTimeout(update, 0);
    const onSelectionChange = () => {
      const selection = window.getSelection();
      if (!selection || selection.isCollapsed) update();
    };
    const onKeyUp = (event: KeyboardEvent) => {
      if (event.key === "Escape") return;
      if (event.shiftKey || event.key.startsWith("Arrow") || event.key === "a") update();
    };
    document.addEventListener("mouseup", onUp);
    document.addEventListener("keyup", onKeyUp);
    document.addEventListener("selectionchange", onSelectionChange);
    return () => {
      document.removeEventListener("mouseup", onUp);
      document.removeEventListener("keyup", onKeyUp);
      document.removeEventListener("selectionchange", onSelectionChange);
    };
  }, [update]);

  useEffect(() => {
    if (!shown) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setShown(null);
        return;
      }
      // Keyboard access: Tab after selecting moves into the toolbar.
      if (
        event.key === "Tab" &&
        !event.shiftKey &&
        !toolbar.current?.contains(document.activeElement)
      ) {
        const first = toolbar.current?.querySelector("button");
        if (first) {
          event.preventDefault();
          first.focus();
        }
      }
    };
    const onPointerDown = (event: MouseEvent) => {
      if (!toolbar.current?.contains(event.target as Node)) setShown(null);
    };
    const onScroll = () => setShown(null);
    document.addEventListener("keydown", onKeyDown);
    document.addEventListener("mousedown", onPointerDown);
    window.addEventListener("scroll", onScroll, true);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      document.removeEventListener("mousedown", onPointerDown);
      window.removeEventListener("scroll", onScroll, true);
    };
  }, [shown]);

  if (!shown || typeof document === "undefined") return null;

  const act = (prompt: string) => {
    onQuote(quotedPrompt(shown.text, prompt));
    setShown(null);
    window.getSelection()?.removeAllRanges();
  };

  return createPortal(
    <div
      ref={toolbar}
      role="toolbar"
      aria-label="Selected text"
      data-testid="selection-toolbar"
      // Keep the selection when a button is pressed with the mouse.
      onMouseDown={(event) => event.preventDefault()}
      style={{ top: shown.top, left: shown.left }}
      className="bg-foreground text-background animate-in fade-in-0 zoom-in-95 fixed z-50 flex -translate-x-1/2 items-center gap-0.5 rounded-lg p-1 font-sans text-xs shadow-lg duration-100"
    >
      <button
        type="button"
        data-testid="selection-ask"
        onClick={() => act(SELECTION_PROMPTS.followUp)}
        className="hover:bg-background/15 focus-visible:ring-background/60 inline-flex h-7 items-center gap-1.5 rounded-md px-2 font-medium outline-none focus-visible:ring-2"
      >
        <MessageSquarePlus className="size-3.5" aria-hidden="true" /> Ask follow-up
      </button>
      <button
        type="button"
        data-testid="selection-rewrite"
        onClick={() => act(SELECTION_PROMPTS.rewrite)}
        className="hover:bg-background/15 focus-visible:ring-background/60 inline-flex h-7 items-center gap-1.5 rounded-md px-2 font-medium outline-none focus-visible:ring-2"
      >
        <PenLine className="size-3.5" aria-hidden="true" /> Rewrite this
      </button>
    </div>,
    document.body,
  );
}
