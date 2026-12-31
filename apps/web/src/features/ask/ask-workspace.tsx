"use client";

import {
  ArrowRight,
  FilePen,
  Library,
  Lightbulb,
  NotebookPen,
  type LucideIcon,
} from "lucide-react";
import type { Route } from "next";
import Link from "next/link";
import { useRouter, useSearchParams, useSelectedLayoutSegment } from "next/navigation";
import {
  Suspense,
  useCallback,
  useEffect,
  useRef,
  useState,
  useSyncExternalStore,
  type ReactNode,
} from "react";

import { Button } from "@devasya/ui/components/button";
import { Spinner } from "@devasya/ui/components/spinner";

import type { Message } from "@/lib/api/ask-schemas";

import { useSessionUser } from "../auth/session-provider";
import { useChangesetList } from "../changesets/use-changesets";
import { useCapabilities } from "../workspace/use-capabilities";
import { useWorkspaceScope } from "../workspace/use-workspace";
import { useWorkspaceState } from "../workspace/workspace-provider";
import { Composer, type ComposerVoice } from "./composer";
import type { StreamState } from "./stream-state";
import { Thread } from "./thread";
import { ASK_MAX_QUESTION_CHARS, useAskController } from "./use-ask-controller";
import { actionBlocker, useChatActions } from "./use-chat-actions";
import { NOTHING_TO_SAVE } from "./route-message";
import { useChatVoice, type VoiceActionHandler } from "./use-chat-voice";
import { useConversation } from "./use-conversations";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export const STARTERS: readonly { label: string; text: string }[] = [
  { label: "Explain a concept simply", text: "Explain this concept simply: " },
  { label: "Save a note", text: "Save: " },
  { label: "What's in my workspace?", text: "What's in my workspace?" },
  { label: "Update a page", text: "Update the project page with " },
];

const STARTER_ICONS: Record<string, LucideIcon> = {
  "Explain a concept simply": Lightbulb,
  "Save a note": NotebookPen,
  "What's in my workspace?": Library,
  "Update a page": FilePen,
};

export function firstName(name: string | null | undefined): string | null {
  const first = name?.trim().split(/\s+/)[0];
  return first ? first : null;
}

/** "Good morning, Asha" by local time; "Hello" when the hour or the name is unknown. */
export function greeting(hour: number | null, name: string | null): string {
  if (hour === null) return name ? `Hello, ${name}` : "Hello";
  const part =
    hour >= 5 && hour < 12 ? "morning" : hour >= 12 && hour < 18 ? "afternoon" : "evening";
  return name ? `Good ${part}, ${name}` : "Hello";
}

const noSubscribe = () => () => undefined;
/** The local hour, only on the client (the server render says "Hello"). */
function useLocalHour(): number | null {
  return useSyncExternalStore(
    noSubscribe,
    () => new Date().getHours(),
    () => null,
  );
}

/** The text of the latest real answer in this conversation (what "save this" refers to). */
export function lastAnswerOf(
  messages: readonly Message[] | undefined,
  stream: StreamState,
  conversationId: string | null,
): string | null {
  if (stream.phase === "done" && stream.final && stream.conversationId === conversationId) {
    if (stream.final.content.trim()) return stream.final.content;
  }
  for (let i = (messages?.length ?? 0) - 1; i >= 0; i -= 1) {
    const message = messages![i]!;
    if (message.role !== "assistant" || message.metadata.kind === "action") continue;
    if (message.status === "completed" && message.content.trim()) return message.content;
  }
  return null;
}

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

function AskUnavailable({ reason }: { reason: string | null }) {
  return (
    <p
      role="status"
      data-testid="ask-unavailable"
      className="text-muted-foreground bg-surface-muted rounded-2xl px-4 py-3 text-sm"
    >
      Devasya can&apos;t answer questions right now.{" "}
      {reason ?? "This server can't answer questions at the moment."}
    </p>
  );
}

function PendingReview() {
  const list = useChangesetList("awaiting_approval");
  const count = list.data?.items.length ?? 0;
  if (count === 0) return null;
  const more = list.data?.next_cursor ? "+" : "";
  return (
    <Link
      href={"/review" as Route}
      data-testid="pending-review"
      className="text-muted-foreground hover:text-foreground focus-visible:ring-ring mx-auto flex w-fit items-center justify-center gap-1.5 rounded-full px-3 py-1 text-sm transition-colors outline-none focus-visible:ring-2"
    >
      <span aria-hidden="true" className="bg-accent size-1.5 rounded-full" />
      {count}
      {more} {count === 1 && !more ? "change" : "changes"} waiting for review
      <ArrowRight className="size-3.5" aria-hidden="true" />
    </Link>
  );
}

/**
 * The chat: one conversation thread and one composer. Lives in the /ask layout so a stream
 * (or a voice session) survives the URL change from /ask to /ask/<id> when a conversation
 * is created. An empty, new conversation is the landing screen.
 */
export function AskWorkspace({ children }: { children: ReactNode }) {
  const workspace = useWorkspaceState();
  const user = useSessionUser();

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
  const name = firstName(workspace.profile.display_name ?? user.displayName);
  // Keyed by workspace: switching workspaces ends any stream or voice session.
  return (
    <ChatSurface key={workspace.workspace.id} workspaceId={workspace.workspace.id} name={name}>
      {children}
    </ChatSurface>
  );
}

function ChatSurface({
  workspaceId,
  name,
  children,
}: {
  workspaceId: string;
  name: string | null;
  children: ReactNode;
}) {
  const segment = useSelectedLayoutSegment();
  const router = useRouter();
  const scope = useWorkspaceScope();
  const conversationId = segment && UUID.test(segment) ? segment.toLowerCase() : null;
  const goTo = useCallback(
    (id: string) => router.replace(`/ask/${id}` as Route, { scroll: false }),
    [router],
  );
  const { state, graphs, send, stop, reset } = useAskController(goTo);
  const capabilities = useCapabilities();
  const caps = capabilities.data;
  const detail = useConversation(conversationId);
  const actions = useChatActions({ conversationId, capabilities: caps, onConversation: goTo });
  const [draft, setDraft] = useState("");
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const hour = useLocalHour();

  // Unknown (loading or failed capabilities) never blocks asking; only an explicit "no".
  const askCapability = caps?.ask ?? null;
  const askBlocked = askCapability !== null && !askCapability.available;
  const askReason = askCapability?.reason ?? "This server can't answer questions at the moment.";
  const streaming = state.phase === "streaming";
  const lastAnswer = lastAnswerOf(detail.data?.messages, state, conversationId);

  const phase = state.phase;
  const onUrlQuestion = useCallback(
    (question: string) => {
      if (phase !== "idle") reset();
      void send(question, null);
    },
    [phase, reset, send],
  );

  /** A finished answer still on screen would otherwise render below the new action. */
  const clearSettledStream = () => {
    if (state.phase !== "idle" && state.phase !== "streaming") reset();
  };

  /**
   * A spoken save or task the user confirmed on screen (routed by `useChatVoice` with the
   * same `interpretMessage` as typed text). The heard words are kept when they were corrected.
   */
  const onVoiceAction: VoiceActionHandler = async (route, text, original) => {
    clearSettledStream();
    const heard = original.trim() !== text.trim() ? original : undefined;
    if (route.kind === "capture") {
      if (!route.content) {
        actions.setError(NOTHING_TO_SAVE);
        return "failed";
      }
      return (await actions.saveText(route.content, text, heard)) ? "saved" : "failed";
    }
    return (await actions.startTask(text, route.request, heard)) ? "task_started" : "failed";
  };
  const voice = useChatVoice({
    workspaceId,
    conversationId,
    onConversation: goTo,
    lastAnswer,
    onAction: onVoiceAction,
    onUnconfirmed: (transcript) => setDraft((current) => (current.trim() ? current : transcript)),
  });

  const composerVoice: ComposerVoice = {
    available: caps ? caps.voice.available : capabilities.isError ? false : null,
    reason: caps?.voice.reason ?? null,
    open: voice.open,
    state: voice.state,
    problem: voice.problem,
    start: voice.start,
    end: voice.end,
    stopSpeaking: voice.stopSpeaking,
    confirmation: voice.pending
      ? {
          utteranceId: voice.pending.utteranceId,
          transcript: voice.pending.transcript,
          confirm: voice.confirm,
          answerInstead: voice.answerInstead,
          cancel: voice.cancel,
        }
      : null,
  };

  const composer = (
    <Composer
      value={draft}
      onChange={setDraft}
      textareaRef={textareaRef}
      lastAnswer={lastAnswer}
      streaming={streaming}
      busy={actions.pending}
      error={actions.error}
      onError={actions.setError}
      onStop={stop}
      onAsk={(question) => {
        if (askBlocked) {
          actions.setError(askReason);
          return;
        }
        actions.clearError();
        if (state.phase !== "idle") reset();
        void send(question, conversationId);
      }}
      onCapture={(content, text) => {
        clearSettledStream();
        return actions.saveText(content, text);
      }}
      onTask={(text, request) => {
        clearSettledStream();
        return actions.startTask(text, request);
      }}
      onAttach={(file) => {
        clearSettledStream();
        return actions.attachFile(file);
      }}
      attachBlocked={actionBlocker("capture", scope?.role ?? null, caps)}
      voice={composerVoice}
    />
  );

  const landing = conversationId === null && state.phase === "idle";

  return (
    <div className="-m-4 flex h-[calc(100%+2rem)] min-h-0 flex-col sm:-m-8 sm:h-[calc(100%+4rem)]">
      <Suspense fallback={null}>
        <QuestionFromUrl ready={capabilities.isFetched && !askBlocked} onQuestion={onUrlQuestion} />
      </Suspense>
      {landing ? (
        <section
          aria-label="New conversation"
          data-testid="ask-landing"
          className="flex min-h-0 flex-1 flex-col items-center justify-center overflow-y-auto px-4 pt-8 pb-[max(2rem,10vh)] sm:px-6"
        >
          <div className="animate-rise flex w-full max-w-[45rem] flex-col gap-6">
            <div className="flex flex-col items-center gap-2 text-center">
              <h1
                className="text-display font-semibold text-balance sm:text-[2.25rem]"
                data-testid="ask-greeting"
              >
                {greeting(hour, name)}
              </h1>
              <p className="text-muted-foreground text-base">What can I help with?</p>
            </div>
            {askBlocked ? <AskUnavailable reason={askCapability?.reason ?? null} /> : null}
            {composer}
            <ul aria-label="Suggestions" className="flex flex-wrap justify-center gap-2">
              {STARTERS.map((starter) => {
                const Icon = STARTER_ICONS[starter.label];
                return (
                  <li key={starter.label}>
                    <button
                      type="button"
                      data-testid="starter-suggestion"
                      onClick={() => {
                        setDraft(starter.text);
                        actions.clearError();
                        requestAnimationFrame(() => {
                          const el = textareaRef.current;
                          if (!el) return;
                          el.focus();
                          el.setSelectionRange(el.value.length, el.value.length);
                        });
                      }}
                      className="text-muted-foreground hover:text-foreground hover:border-border-strong bg-surface hover:bg-surface-muted focus-visible:ring-ring inline-flex h-9 items-center gap-2 rounded-full border px-3.5 text-[0.8125rem] shadow-xs transition-colors outline-none focus-visible:ring-2"
                    >
                      {Icon ? <Icon className="size-3.5 shrink-0" aria-hidden="true" /> : null}
                      {starter.label}
                    </button>
                  </li>
                );
              })}
            </ul>
            <PendingReview />
          </div>
        </section>
      ) : (
        <section aria-label="Conversation" className="flex min-h-0 flex-1 flex-col">
          <Thread
            conversationId={conversationId}
            stream={state}
            graphs={graphs}
            onRetry={() => {
              if (state.question) void send(state.question, state.conversationId ?? conversationId);
            }}
          />
          <div className="before:from-background relative mx-auto flex w-full max-w-(--chat-column) flex-col gap-2 px-4 pb-4 before:pointer-events-none before:absolute before:inset-x-0 before:-top-8 before:h-8 before:bg-linear-to-t before:to-transparent sm:px-6 sm:pb-6">
            {askBlocked ? <AskUnavailable reason={askCapability?.reason ?? null} /> : null}
            {composer}
          </div>
        </section>
      )}
      {children}
    </div>
  );
}
