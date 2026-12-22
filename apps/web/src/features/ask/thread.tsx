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
      className="border-destructive/40 bg-destructive/5 flex flex-col items-start gap-2 rounded-md border p-3 text-sm"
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
  const empty = history.length === 0 && !streamHere;
  const showQuestion = streamHere && !(stream.phase === "failed" && stream.settled);

  return (
    <div
      ref={scroller}
      onScroll={onScroll}
      data-testid="ask-thread"
      className="flex min-h-0 flex-1 flex-col gap-6 overflow-y-auto px-1 py-4"
    >
      {loading ? (
        <p className="text-muted-foreground flex items-center gap-2 text-sm">
          <Spinner label="Loading conversation" /> Loading conversation…
        </p>
      ) : null}
      {!loading && empty ? (
        <div className="m-auto max-w-md text-center">
          <h1 className="text-xl font-semibold tracking-tight">Ask your workspace</h1>
          <p className="text-muted-foreground mt-2 text-sm">
            Answers come only from your pages and always cite them. If the workspace does not
            contain the answer, Devasya says so instead of guessing.
          </p>
        </div>
      ) : null}
      {history.map((message) =>
        message.role === "user" ? (
          <UserBubble key={message.id} text={message.content} />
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
        <StreamingAnswer stage={stream.stage} text={stream.text} graph={stream.graph} />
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
  );
}
