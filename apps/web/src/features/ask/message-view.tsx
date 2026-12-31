"use client";

import { AlertTriangle, Ban, Check, Copy, FileText, Globe, SearchX } from "lucide-react";
import type { Route } from "next";
import Link from "next/link";
import { useEffect, useState, type ReactNode } from "react";

import { Badge } from "@devasya/ui/components/badge";
import { SuccessCheck } from "@devasya/ui/components/success-check";
import { cn } from "@devasya/ui/lib/utils";

import type { AskStage, Message } from "@/lib/api/ask-schemas";
import type { AskGraph } from "@/lib/api/graph-schemas";

import { ArtifactChips } from "./artifact-chips";
import { citationMap } from "./citation-link";
import { GraphContextPanel } from "./graph-context-panel";
import { MarkdownView } from "./markdown-view";
import { askFailure } from "./messages";
import { SourceList, SourcesRow } from "./source-list";
import { TaskCard } from "./task-card";
import { webSourceMap, WebSourcesList } from "./web-sources";

export const STAGE_LABEL: Record<AskStage, string> = {
  retrieving: "Looking through your pages…",
  reranking: "Looking through your pages…",
  generating: "Writing…",
};
export const STARTING_LABEL = "Thinking…";
export const GENERAL_ANSWER_LABEL = "General answer · not from your pages";

/** Answers sit directly on the canvas: no bubble, no avatar column. */
const ANSWER_CLASS = "animate-rise flex flex-col";
const ANSWER_BODY_CLASS = "flex min-w-0 flex-1 flex-col gap-3";
/** The reading style of answers: serif prose at 17px with generous leading. */
export const ANSWER_PROSE_CLASS = "font-serif text-answer";

/** Devasya's tiny ink mark; it breathes slowly while Devasya is thinking. */
export function AssistantAvatar({ thinking = false }: { thinking?: boolean }) {
  return (
    <span
      aria-hidden="true"
      data-testid="assistant-avatar"
      data-thinking={thinking || undefined}
      className="relative flex size-4 shrink-0 items-center justify-center"
    >
      <span
        className={cn(
          "bg-foreground size-2 rounded-full",
          thinking && "animate-pulse motion-reduce:animate-none",
        )}
      />
    </span>
  );
}

const CONFIDENCE_LABEL = { high: "High", medium: "Medium", low: "Low", none: "None" } as const;

export function UserBubble({ text }: { text: string }) {
  return (
    <div className="animate-rise flex justify-end" data-testid="user-message">
      <p className="bg-muted text-foreground max-w-[85%] rounded-3xl px-4 py-2.5 text-[0.9375rem] leading-relaxed break-words whitespace-pre-wrap sm:max-w-[75%]">
        {text}
      </p>
    </div>
  );
}

const CITE_MARKER = /\s?\[\s*[SW]\d{1,4}(?:\s*[,;]\s*[SW]\d{1,4})*\s*\]/g;

/** The answer as plain Markdown for the clipboard, without `[S1]` / `[W1]` source markers. */
export function answerForClipboard(content: string): string {
  return content.replace(CITE_MARKER, "").trim();
}

const COPIED_MS = 1600;

/** Quiet actions under a finished answer. */
export function AnswerActions({ content, children }: { content: string; children?: ReactNode }) {
  const [copied, setCopied] = useState<"idle" | "copied" | "failed">("idle");
  useEffect(() => {
    if (copied === "idle") return;
    const timer = window.setTimeout(() => setCopied("idle"), COPIED_MS);
    return () => window.clearTimeout(timer);
  }, [copied]);

  async function copy() {
    try {
      await navigator.clipboard.writeText(answerForClipboard(content));
      setCopied("copied");
    } catch {
      setCopied("failed");
    }
  }

  const label =
    copied === "copied" ? "Copied" : copied === "failed" ? "Couldn't copy" : "Copy answer";
  return (
    <div data-testid="answer-actions" className="-ml-1.5 flex items-center gap-0.5">
      <button
        type="button"
        onClick={() => void copy()}
        aria-label={label}
        title={label}
        data-testid="answer-copy"
        data-state={copied}
        className="text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:ring-ring inline-flex size-7 items-center justify-center rounded-md transition-colors outline-none focus-visible:ring-2"
      >
        {copied === "copied" ? (
          <Check className="text-success animate-pop size-3.5" aria-hidden="true" />
        ) : (
          <Copy className="size-3.5" aria-hidden="true" />
        )}
      </button>
      <span aria-live="polite" className="sr-only">
        {copied === "idle" ? "" : label}
      </span>
      {children}
    </div>
  );
}

/** Older grounded answers (no `answer_mode`): confidence badge or "not enough information". */
function ConfidenceNote({ message }: { message: Message }) {
  const { confidence, insufficient_evidence } = message.metadata;
  if (insufficient_evidence || confidence === "none") {
    return (
      <p
        data-testid="insufficient-evidence"
        className="text-muted-foreground bg-surface-muted flex items-center gap-2 rounded-xl px-3 py-2.5 text-xs"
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

function StatusNotes({ message }: { message: Message }) {
  return (
    <>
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
    </>
  );
}

/** "Saved as a page: <title>" with a link, for an action line recorded by the server. */
export function CaptureActionRow({ pageId, title }: { pageId: string; title: string }) {
  return (
    <div
      data-testid="action-capture"
      className="animate-scale-in bg-surface flex flex-wrap items-center gap-x-2.5 gap-y-1 self-start rounded-2xl border py-2 pr-4 pl-2 text-sm shadow-xs"
    >
      <span className="bg-accent-subtle text-accent relative flex size-7 shrink-0 items-center justify-center rounded-lg">
        <FileText className="size-3.5" aria-hidden="true" />
        {/* The "saved" moment: a check pops onto the page icon. */}
        <SuccessCheck className="ring-surface absolute -right-1.5 -bottom-1.5 size-3.5 rounded-full ring-2" />
      </span>
      <span>
        Saved as a page: <span className="font-medium">{title || "Untitled"}</span>
      </span>
      <Link
        href={`/pages/${pageId}` as Route}
        data-testid="action-open-page"
        className="text-accent font-medium underline-offset-4 hover:underline"
      >
        Open page
      </Link>
    </div>
  );
}

/** An assistant line that records something Devasya did (a saved page or a started task). */
export function ActionMessage({ message }: { message: Message }) {
  const action = message.metadata.action;
  if (!action) {
    return (
      <p data-testid="action-message" className="text-muted-foreground text-sm">
        {message.content}
      </p>
    );
  }
  if (action.type === "capture") {
    return <CaptureActionRow pageId={action.page_id} title={action.title} />;
  }
  return <TaskCard runId={action.run_id} title={action.title} />;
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
  if (message.metadata.kind === "action") return <ActionMessage message={message} />;

  const graphContext = graph ?? message.metadata.graph ?? null;
  const copyable = message.status === "completed" && message.content.trim() !== "";
  const mode = message.metadata.answer_mode;
  const webSources = message.metadata.web_sources;
  const body = message.content ? (
    <div data-answer-body="" data-message-id={message.id}>
      <MarkdownView
        text={message.content}
        citations={citationMap(message.citations)}
        webSources={webSourceMap(webSources)}
        conversationId={conversationId}
        className={ANSWER_PROSE_CLASS}
      />
    </div>
  ) : null;
  const footer = (
    <>
      <WebSourcesList sources={webSources} />
      {copyable ? <ArtifactChips messageId={message.id} content={message.content} /> : null}
      {copyable ? <AnswerActions content={message.content} /> : null}
    </>
  );

  if (mode === "general" || mode === "workspace") {
    return (
      <article
        aria-label="Answer"
        data-testid="assistant-message"
        data-status={message.status}
        data-answer-mode={mode}
        className={ANSWER_CLASS}
      >
        <div className={ANSWER_BODY_CLASS}>
          {body}
          <StatusNotes message={message} />
          {mode === "general" ? (
            message.status === "completed" ? (
              <p
                data-testid="general-answer-label"
                className="text-muted-foreground flex items-center gap-1.5 text-xs"
              >
                <Globe className="size-3.5 shrink-0" aria-hidden="true" />
                {GENERAL_ANSWER_LABEL}
              </p>
            ) : null
          ) : (
            <SourcesRow citations={message.citations} conversationId={conversationId} />
          )}
          {footer}
        </div>
      </article>
    );
  }

  // Older grounded answers keep their original presentation.
  const insufficient = message.metadata.insufficient_evidence === true;
  return (
    <article
      aria-label="Answer"
      data-testid="assistant-message"
      data-status={message.status}
      className={ANSWER_CLASS}
    >
      <div className={ANSWER_BODY_CLASS}>
        {insufficient ? <ConfidenceNote message={message} /> : null}
        {body}
        {insufficient ? null : <ConfidenceNote message={message} />}
        <StatusNotes message={message} />
        <GraphContextPanel graph={graphContext} />
        <SourceList citations={message.citations} conversationId={conversationId} />
        {footer}
      </div>
    </article>
  );
}

/** The answer being streamed: raw text, no citation links until the validated `done`. */
export function StreamingAnswer({ stage, text }: { stage: AskStage | null; text: string }) {
  return (
    <article
      aria-label="Answer"
      aria-busy="true"
      data-testid="streaming-answer"
      className={ANSWER_CLASS}
    >
      <div className={ANSWER_BODY_CLASS}>
        <p
          role="status"
          data-testid="ask-stage"
          data-stage={stage ?? "starting"}
          className="text-muted-foreground flex h-6 items-center gap-2 text-xs font-medium"
        >
          <AssistantAvatar thinking />
          <span>{stage ? STAGE_LABEL[stage] : STARTING_LABEL}</span>
        </p>
        {text ? (
          <MarkdownView
            text={text}
            citations={new Map()}
            conversationId={null}
            streaming
            className={ANSWER_PROSE_CLASS}
          />
        ) : null}
      </div>
    </article>
  );
}
