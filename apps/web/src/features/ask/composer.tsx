"use client";

import { SendHorizontal, Square } from "lucide-react";
import { useId, useState, type KeyboardEvent } from "react";

import { Button } from "@devasya/ui/components/button";

import { ASK_MAX_QUESTION_CHARS } from "./use-ask-controller";

export function Composer({
  streaming,
  disabled,
  onSend,
  onStop,
  useGraph = null,
  onUseGraphChange,
}: {
  streaming: boolean;
  disabled: boolean;
  onSend: (question: string) => void;
  onStop: () => void;
  /** null: the toggle was never touched, so the server default applies. */
  useGraph?: boolean | null;
  onUseGraphChange?: (value: boolean) => void;
}) {
  const [draft, setDraft] = useState("");
  const counterId = useId();
  const length = draft.trim().length;
  const tooLong = draft.length > ASK_MAX_QUESTION_CHARS;
  const canSend = !disabled && !streaming && length > 0 && !tooLong;

  function submit() {
    if (!canSend) return;
    const question = draft.trim();
    setDraft("");
    onSend(question);
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      submit();
    }
  }

  return (
    <form
      className="flex flex-col gap-1"
      onSubmit={(event) => {
        event.preventDefault();
        submit();
      }}
    >
      <div className="bg-surface focus-within:ring-ring flex items-end gap-2 rounded-xl border p-2 focus-within:ring-2">
        <textarea
          aria-label="Your question"
          aria-describedby={counterId}
          aria-invalid={tooLong}
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={onKeyDown}
          rows={2}
          placeholder="Ask about your workspace…"
          className="placeholder:text-muted-foreground max-h-48 min-h-10 flex-1 resize-none bg-transparent px-2 py-1.5 text-sm outline-none"
        />
        {streaming ? (
          <Button type="button" variant="outline" onClick={onStop} data-testid="ask-stop">
            <Square aria-hidden="true" /> Stop
          </Button>
        ) : (
          <Button type="submit" disabled={!canSend} data-testid="ask-send">
            <SendHorizontal aria-hidden="true" /> Send
          </Button>
        )}
      </div>
      <p
        id={counterId}
        className={`px-2 text-xs ${tooLong ? "text-destructive" : "text-muted-foreground"}`}
      >
        <span aria-live="polite">
          {draft.length}/{ASK_MAX_QUESTION_CHARS}
        </span>{" "}
        · Enter to send, Shift+Enter for a new line
      </p>
      {onUseGraphChange ? (
        <details className="text-muted-foreground px-2 text-xs" data-testid="ask-options">
          <summary className="w-fit cursor-pointer select-none">Options</summary>
          <label className="mt-1 flex w-fit items-center gap-2">
            <input
              type="checkbox"
              checked={useGraph === true}
              onChange={(event) => onUseGraphChange(event.target.checked)}
              className="accent-accent"
              data-testid="ask-use-graph"
            />
            Use knowledge graph
            {useGraph === null ? <span>(workspace default)</span> : null}
          </label>
        </details>
      ) : null}
    </form>
  );
}
