"use client";

import { AlertTriangle, MessageSquareText, RotateCcw } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useRef } from "react";

import { Button } from "@devasya/ui/components/button";
import { EmptyState } from "@devasya/ui/components/empty-state";
import { Spinner } from "@devasya/ui/components/spinner";

import type { Message } from "@/lib/api/ask-schemas";
import type { AskGraph } from "@/lib/api/graph-schemas";
import { isApiError } from "@/lib/api/errors";

import { askFailure } from "./messages";
import { AssistantMessage, StreamingAnswer, UserBubble } from "./message-view";
import type { StreamState } from "./stream-state";
import { useConversation } from "./use-conversations";

const STICK_THRESHOLD_PX = 64;

/** A failed request (service problem), styled and worded unlike an abstention. */
export function AskFailureNotice({
  code,
  onRetry,
}: {
  code: string | undefined;
  onRetry: () => void;
}) {
  const failure = askFailure(code);
  return (
    <div
      role="alert"
      data-testid="ask-error"
      data-error-kind={failure.kind}
      data-error-code={code ?? ""}
      className="animate-rise border-destructive/25 bg-destructive/5 flex flex-col items-start gap-2 rounded-2xl border px-4 py-3 text-sm"
    >
      <p className="text-destructive flex items-center gap-2 font-medium">
        <AlertTriangle className="size-4 shrink-0" aria-hidden="true" />
        {failure.title}
      </p>
      <p className="text-muted-foreground">{failure.detail}</p>
      {failure.retryable ? (
        <Button size="sm" variant="outline" onClick={onRetry}>
          <RotateCcw aria-hidden="true" /> Try again
        </Button>
      ) : null}
    </div>
  );
}

/** What speech recognition heard, when the user corrected it before confirming. */
export function heardText(message: Message): string | null {
  const heard = message.metadata.original_text?.trim();
  return heard && heard !== message.content.trim() ? heard : null;
}

function UserMessage({ message }: { message: Message }) {
  const heard = heardText(message);
  return (
    <div className="flex flex-col gap-1">
      <UserBubble text={message.content} />
      {heard ? (
        <p
          data-testid="user-message-heard"
          className="text-muted-foreground max-w-[85%] self-end text-right text-xs break-words"
        >
          Heard: <span className="italic">{heard}</span>
        </p>
      ) : null}
    </div>
  );
}

export function Thread({
  conversationId,
  stream,
  graphs = {},
  onRetry,
}: {
  conversationId: string | null;
  stream: StreamState;
  /** Graph context of answers streamed in this session, by assistant message id. */
  graphs?: Readonly<Record<string, AskGraph>>;
  onRetry: () => void;
}) {
  const detail = useConversation(conversationId);
  const scroller = useRef<HTMLDivElement>(null);
  const stick = useRef(true);

  const streamHere = stream.phase !== "idle" && stream.conversationId === conversationId;
  const history: Message[] = (detail.data?.messages ?? []).filter(
    (m) => !(streamHere && stream.messageIds.includes(m.id)),
  );

  const onScroll = useCallback(() => {
    const el = scroller.current;
    if (!el) return;
    stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < STICK_THRESHOLD_PX;
  }, []);

  useEffect(() => {
    stick.current = true;
  }, [conversationId]);

  // Stick to the bottom while content grows, unless the user scrolled up.
  useEffect(() => {
    const el = scroller.current;
    if (el && stick.current) el.scrollTop = el.scrollHeight;
  }, [history.length, stream.text, stream.phase, stream.stage, detail.dataUpdatedAt]);

  if (conversationId && detail.isError && !streamHere) {
    return (
      <div className="flex flex-1 items-center justify-center">
        {isApiError(detail.error, "not-found") ? (
          <EmptyState
            icon={MessageSquareText}
            headingAs="h1"
            title="Conversation not found"
            description="It may have been deleted, or it belongs to someone else."
            actions={
              <Button asChild variant="outline">
                <Link href="/ask">Start a new conversation</Link>
              </Button>
            }
          />
        ) : (
          <div role="alert" className="flex flex-col items-start gap-2 text-sm">
            <p className="text-destructive">Could not load this conversation.</p>
            <Button variant="outline" size="sm" onClick={() => void detail.refetch()}>
              Retry
            </Button>
          </div>
        )}
      </div>
    );
  }

  const loading = conversationId !== null && detail.isPending && !streamHere;
  const showQuestion = streamHere && !(stream.phase === "failed" && stream.settled);

  return (
    <div
      ref={scroller}
      onScroll={onScroll}
      data-testid="ask-thread"
      className="min-h-0 flex-1 overflow-y-auto"
    >
      <div className="mx-auto flex w-full max-w-(--chat-column) flex-col gap-8 px-4 pt-8 pb-10 sm:px-6">
        {loading ? (
          <p className="text-muted-foreground flex items-center gap-2 text-sm">
            <Spinner label="Loading conversation" /> Loading conversation…
          </p>
        ) : null}
        {history.map((message) =>
          message.role === "user" ? (
            <UserMessage key={message.id} message={message} />
          ) : (
            <AssistantMessage
              key={message.id}
              message={message}
              conversationId={conversationId}
              graph={graphs[message.id] ?? null}
            />
          ),
        )}
        {showQuestion && stream.question ? <UserBubble text={stream.question} /> : null}
        {streamHere && stream.phase === "streaming" ? (
          <StreamingAnswer stage={stream.stage} text={stream.text} />
        ) : null}
        {streamHere && stream.phase === "done" && stream.final ? (
          <AssistantMessage
            message={stream.final}
            conversationId={stream.conversationId}
            graph={stream.graph ?? graphs[stream.final.id] ?? null}
          />
        ) : null}
        {streamHere && stream.phase === "failed" && !stream.stopped ? (
          <AskFailureNotice code={stream.error?.code} onRetry={onRetry} />
        ) : null}
      </div>
    </div>
  );
}
