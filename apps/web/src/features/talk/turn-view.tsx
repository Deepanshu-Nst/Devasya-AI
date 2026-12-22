"use client";

import { Ban, Loader2, Volume2 } from "lucide-react";

import { citationMap } from "../ask/citation-link";
import { MarkdownView } from "../ask/markdown-view";
import { SourceList } from "../ask/source-list";
import { UserBubble } from "../ask/message-view";
import type { TurnView } from "./state";

/** One spoken exchange: what the user said and what Devasya answered. */
export function TurnItem({ turn, speaking }: { turn: TurnView; speaking: boolean }) {
  return (
    <li
      data-testid="voice-turn"
      data-turn-id={turn.turnId}
      data-status={turn.status}
      data-mode={turn.mode}
      className="flex flex-col gap-3"
    >
      {turn.userText ? <UserBubble text={turn.userText} /> : null}
      <article aria-label="Answer" className="flex flex-col gap-3" data-testid="voice-answer">
        {turn.answer ? (
          <MarkdownView
            text={turn.answer}
            citations={turn.status === "done" ? citationMap(turn.citations) : new Map()}
            conversationId={turn.conversationId}
          />
        ) : turn.status === "thinking" ? (
          <p className="text-muted-foreground flex items-center gap-2 text-xs">
            <Loader2 className="size-3.5 animate-spin" aria-hidden="true" /> Thinking…
          </p>
        ) : null}
        {speaking ? (
          <p
            data-testid="speaking-indicator"
            className="text-muted-foreground flex items-center gap-2 text-xs"
          >
            <Volume2 className="size-3.5" aria-hidden="true" /> Speaking…
          </p>
        ) : null}
        {turn.status === "interrupted" ? (
          <p
            data-testid="turn-interrupted"
            className="text-muted-foreground flex items-center gap-2 text-xs"
          >
            <Ban className="size-3.5" aria-hidden="true" /> Interrupted.
          </p>
        ) : null}
        {turn.status === "done" ? (
          <SourceList citations={turn.citations} conversationId={turn.conversationId} />
        ) : null}
      </article>
    </li>
  );
}
