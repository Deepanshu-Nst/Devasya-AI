"use client";

import { PanelLeft } from "lucide-react";
import { useRouter, useSelectedLayoutSegment } from "next/navigation";
import { useState, type ReactNode } from "react";

import { Button } from "@devasya/ui/components/button";
import { Spinner } from "@devasya/ui/components/spinner";

import { useWorkspaceState } from "../workspace/workspace-provider";
import { Composer } from "./composer";
import { ConversationList } from "./conversation-list";
import { Thread } from "./thread";
import { useAskController } from "./use-ask-controller";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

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
        <div className="mx-auto flex min-h-0 w-full max-w-3xl flex-1 flex-col gap-3">
          <Thread
            conversationId={conversationId}
            stream={state}
            graphs={graphs}
            onRetry={() => {
              if (retryQuestion)
                void send(retryQuestion, state.conversationId ?? conversationId, useGraph);
            }}
          />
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
        </div>
      </section>
      {children}
    </div>
  );
}
