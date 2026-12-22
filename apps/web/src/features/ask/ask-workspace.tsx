"use client";

import { Info, PanelLeft } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams, useSelectedLayoutSegment } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState, type ReactNode } from "react";

import { Button } from "@devasya/ui/components/button";
import { Spinner } from "@devasya/ui/components/spinner";

import { usePageChildren } from "../pages/use-pages";
import { useCapabilities } from "../workspace/use-capabilities";
import { useWorkspaceState } from "../workspace/workspace-provider";
import { Composer } from "./composer";
import { ConversationList } from "./conversation-list";
import { Thread } from "./thread";
import { ASK_MAX_QUESTION_CHARS, useAskController } from "./use-ask-controller";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/**
 * Starts a new conversation with `?q=` once (from the command palette or a link), then
 * strips the parameter so a reload or back navigation does not ask again.
 */
function QuestionFromUrl({
  ready,
  onQuestion,
}: {
  ready: boolean;
  onQuestion: (question: string) => void;
}) {
  const params = useSearchParams();
  const router = useRouter();
  const handled = useRef<string | null>(null);
  const question = (params.get("q") ?? "").trim().slice(0, ASK_MAX_QUESTION_CHARS);
  useEffect(() => {
    if (!question) {
      // The parameter was stripped: the same question may be asked again from the palette.
      handled.current = null;
      return;
    }
    if (!ready || handled.current === question) return;
    handled.current = question;
    onQuestion(question);
    router.replace("/ask", { scroll: false });
  }, [ready, question, onQuestion, router]);
  return null;
}

function EmptyWorkspaceHint() {
  return (
    <div
      data-testid="ask-empty-workspace"
      className="bg-surface-muted flex items-start gap-2 rounded-md border p-3 text-sm"
    >
      <Info className="text-muted-foreground mt-0.5 size-4 shrink-0" aria-hidden="true" />
      <p>
        Ask answers from your pages. Add a page or capture a note first.{" "}
        <Link href="/pages" className="text-accent underline-offset-2 hover:underline">
          Go to Pages
        </Link>{" "}
        ·{" "}
        <Link href="/inbox" className="text-accent underline-offset-2 hover:underline">
          Capture a note
        </Link>
      </p>
    </div>
  );
}

function AskUnavailable({ reason }: { reason: string | null }) {
  return (
    <div
      role="status"
      data-testid="ask-unavailable"
      className="bg-surface-muted flex flex-col gap-1 rounded-xl border p-4 text-sm"
    >
      <p className="font-medium">{"Ask isn't available right now"}</p>
      <p className="text-muted-foreground">
        {reason ?? "This server can't answer questions at the moment."}
      </p>
    </div>
  );
}

/**
 * Lives in the /ask layout so the stream survives the URL change from /ask to
 * /ask/<id> that happens when a new conversation is created.
 */
export function AskWorkspace({ children }: { children: ReactNode }) {
  const workspace = useWorkspaceState();
  const segment = useSelectedLayoutSegment();
  const router = useRouter();
  const [listOpen, setListOpen] = useState(false);
  const conversationId = segment && UUID.test(segment) ? segment.toLowerCase() : null;
  const [useGraph, setUseGraph] = useState<boolean | null>(null);
  const { state, graphs, send, stop, reset } = useAskController((id) =>
    router.replace(`/ask/${id}`, { scroll: false }),
  );
  const capabilities = useCapabilities();
  const ready = workspace.status === "ready";
  const rootPages = usePageChildren(null, ready);
  // Unknown (loading or failed capabilities) never blocks asking; only an explicit "no".
  const askCapability = capabilities.data?.ask ?? null;
  const askBlocked = askCapability !== null && !askCapability.available;
  const noPages = rootPages.data !== undefined && rootPages.data.length === 0;

  const phase = state.phase;
  const onUrlQuestion = useCallback(
    (question: string) => {
      if (phase !== "idle") reset();
      void send(question, null, useGraph);
    },
    [phase, reset, send, useGraph],
  );

  if (workspace.status === "loading") {
    return (
      <p className="text-muted-foreground flex items-center gap-2 text-sm">
        <Spinner label="Loading workspace" /> Loading…
      </p>
    );
  }
  if (workspace.status === "error") {
    return (
      <div role="alert" className="flex flex-col items-start gap-2 text-sm">
        <p className="text-destructive">Could not load your workspace.</p>
        <Button variant="outline" size="sm" onClick={workspace.retry}>
          Retry
        </Button>
      </div>
    );
  }

  const streaming = state.phase === "streaming";
  const retryQuestion = state.question;

  return (
    <div className="-m-4 flex h-[calc(100%+2rem)] min-h-0 sm:-m-8 sm:h-[calc(100%+4rem)]">
      <aside
        className={`bg-surface-muted w-full shrink-0 flex-col gap-3 border-r p-3 md:flex md:w-64 ${listOpen ? "flex" : "hidden"}`}
      >
        <h2 className="px-1 text-sm font-semibold">Conversations</h2>
        <ConversationList
          activeId={conversationId}
          onSelect={() => setListOpen(false)}
          onDeleted={(id) => {
            if (id === conversationId) router.replace("/ask");
          }}
        />
      </aside>
      <section
        aria-label="Ask"
        className={`min-w-0 flex-1 flex-col gap-3 p-3 sm:p-6 md:flex ${listOpen ? "hidden" : "flex"}`}
      >
        <div className="flex items-center gap-2 md:hidden">
          <Button variant="outline" size="sm" onClick={() => setListOpen(true)}>
            <PanelLeft aria-hidden="true" /> Conversations
          </Button>
        </div>
        <Suspense fallback={null}>
          <QuestionFromUrl
            ready={ready && capabilities.isFetched && !askBlocked}
            onQuestion={onUrlQuestion}
          />
        </Suspense>
        <div className="mx-auto flex min-h-0 w-full max-w-3xl flex-1 flex-col gap-3">
          {noPages && conversationId === null && state.phase === "idle" ? (
            <EmptyWorkspaceHint />
          ) : null}
          <Thread
            conversationId={conversationId}
            stream={state}
            graphs={graphs}
            onRetry={() => {
              if (retryQuestion)
                void send(retryQuestion, state.conversationId ?? conversationId, useGraph);
            }}
          />
          {askBlocked ? (
            <AskUnavailable reason={askCapability?.reason ?? null} />
          ) : (
            <Composer
              streaming={streaming}
              disabled={false}
              onStop={stop}
              useGraph={useGraph}
              onUseGraphChange={setUseGraph}
              onSend={(question) => {
                if (state.phase !== "idle") reset();
                void send(question, conversationId, useGraph);
              }}
            />
          )}
        </div>
      </section>
      {children}
    </div>
  );
}
