"use client";

import { AlertTriangle, Ban, SearchX } from "lucide-react";

import { Badge } from "@devasya/ui/components/badge";
import { Spinner } from "@devasya/ui/components/spinner";

import type { AskStage, Message } from "@/lib/api/ask-schemas";
import type { AskGraph } from "@/lib/api/graph-schemas";

import { citationMap } from "./citation-link";
import { GraphContextPanel } from "./graph-context-panel";
import { MarkdownView } from "./markdown-view";
import { askFailure } from "./messages";
import { SourceList } from "./source-list";

export const STAGE_LABEL: Record<AskStage, string> = {
  retrieving: "Searching your workspace…",
  reranking: "Ranking the best passages…",
  generating: "Writing the answer…",
};

const CONFIDENCE_LABEL = { high: "High", medium: "Medium", low: "Low", none: "None" } as const;

export function UserBubble({ text }: { text: string }) {
  return (
    <div className="flex justify-end" data-testid="user-message">
      <p className="bg-primary text-primary-foreground max-w-[85%] rounded-2xl rounded-br-sm px-4 py-2 text-sm break-words whitespace-pre-wrap">
        {text}
      </p>
    </div>
  );
}

function ConfidenceNote({ message }: { message: Message }) {
  const { confidence, insufficient_evidence } = message.metadata;
  if (insufficient_evidence || confidence === "none") {
    return (
      <p
        data-testid="insufficient-evidence"
        className="text-muted-foreground bg-surface-muted flex items-center gap-2 rounded-md border border-dashed px-3 py-2 text-xs"
      >
        <SearchX className="size-4 shrink-0" aria-hidden="true" />
        Not enough information in this workspace to answer. Nothing below is cited.
      </p>
    );
  }
  if (!confidence) return null;
  return (
    <Badge
      variant={confidence === "high" ? "success" : "outline"}
      data-testid="confidence"
      data-confidence={confidence}
    >
      Confidence: {CONFIDENCE_LABEL[confidence]}
    </Badge>
  );
}

/** A stored assistant message (history or just completed). Citations are the validated ones. */
export function AssistantMessage({
  message,
  conversationId,
  graph = null,
}: {
  message: Message;
  conversationId: string | null;
  /** Graph context streamed in this session; falls back to the stored metadata. */
  graph?: AskGraph | null;
}) {
  const graphContext = graph ?? message.metadata.graph ?? null;
  const insufficient = message.metadata.insufficient_evidence === true;
  return (
    <article
      aria-label="Answer"
      data-testid="assistant-message"
      data-status={message.status}
      className="flex flex-col gap-3"
    >
      {insufficient ? <ConfidenceNote message={message} /> : null}
      {message.content ? (
        <MarkdownView
          text={message.content}
          citations={citationMap(message.citations)}
          conversationId={conversationId}
        />
      ) : null}
      {insufficient ? null : <ConfidenceNote message={message} />}
      {message.status === "cancelled" ? (
        <p className="text-muted-foreground flex items-center gap-2 text-xs">
          <Ban className="size-3.5" aria-hidden="true" /> Stopped before the answer finished.
        </p>
      ) : null}
      {message.status === "failed" ? (
        <p
          role="note"
          data-testid="answer-failed"
          className="text-destructive flex items-center gap-2 text-xs"
        >
          <AlertTriangle className="size-3.5" aria-hidden="true" />
          {askFailure(message.error_code ?? undefined).title}. This answer could not be generated.
        </p>
      ) : null}
      {message.status === "streaming" || message.status === "pending" ? (
        <p className="text-muted-foreground text-xs">This answer was interrupted.</p>
      ) : null}
      <GraphContextPanel graph={graphContext} />
      <SourceList citations={message.citations} conversationId={conversationId} />
    </article>
  );
}

/** The answer being streamed: raw text, no citation links until the validated `done`. */
export function StreamingAnswer({
  stage,
  text,
  graph = null,
}: {
  stage: AskStage | null;
  text: string;
  graph?: AskGraph | null;
}) {
  return (
    <article
      aria-label="Answer"
      aria-busy="true"
      data-testid="streaming-answer"
      className="flex flex-col gap-3"
    >
      <p
        role="status"
        data-testid="ask-stage"
        data-stage={stage ?? "starting"}
        className="text-muted-foreground flex items-center gap-2 text-xs"
      >
        <Spinner label="Working" />
        {stage ? STAGE_LABEL[stage] : "Sending…"}
      </p>
      {text ? <MarkdownView text={text} citations={new Map()} conversationId={null} /> : null}
      <GraphContextPanel graph={graph} />
    </article>
  );
}
