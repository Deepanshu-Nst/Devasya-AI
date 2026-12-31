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
  useMemo,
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
import { ArtifactPane, useArtifactStore } from "./artifact-pane";
import { currentVersion, editReference } from "./artifacts";
import { appendToDraft, ChatSurfaceContext, type ChatSurfaceActions } from "./chat-context";
import { Composer, type ComposerVoice, type ComposerWebSearch } from "./composer";
import { ModePicker } from "./mode-picker";
import { useAskPreferences } from "./preferences";
import { SelectionToolbar } from "./selection-toolbar";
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

const STARTER_DETAILS: Record<string, { icon: LucideIcon; description: string }> = {
  "Explain a concept simply": { icon: Lightbulb, description: "Plain words and an example" },
  "Save a note": { icon: NotebookPen, description: "Keep a thought as a page" },
  "What's in my workspace?": { icon: Library, description: "A quick tour of your pages" },
  "Update a page": { icon: FilePen, description: "Propose an edit you approve" },
};

/** Width of the reading column (answers, bubbles and the composer). */
const CHAT_COLUMN = "max-w-[44rem]";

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
      className="text-muted-foreground hover:text-foreground hover:bg-surface hover:border-border focus-visible:ring-ring group mx-auto flex w-fit items-center justify-center gap-2 rounded-full border border-transparent px-3 py-1 text-sm transition-colors outline-none hover:shadow-xs focus-visible:ring-2"
    >
      <span aria-hidden="true" className="bg-foreground/70 size-1.5 rounded-full" />
      {count}
      {more} {count === 1 && !more ? "change" : "changes"} waiting for review
      <ArrowRight
        className="size-3.5 transition-transform duration-200 group-hover:translate-x-0.5"
        aria-hidden="true"
      />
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
  const capabilities = useCapabilities();
  const caps = capabilities.data;
  const [preferences, setPreferences] = useAskPreferences();
  // Web search only when the server offers it; an old server never sees the field.
  const webAvailable = caps
    ? caps.web_search?.available === true
    : capabilities.isError
      ? false
      : null;
  const webSearchOn = preferences.webSearch && webAvailable === true;
  const { state, graphs, send, stop, reset } = useAskController(goTo, () => ({
    mode: preferences.mode,
    style: preferences.style,
    webSearch: webSearchOn,
  }));
  const detail = useConversation(conversationId);
  const actions = useChatActions({ conversationId, capabilities: caps, onConversation: goTo });
  const [draft, setDraft] = useState("");
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const hour = useLocalHour();
  const artifacts = useArtifactStore();

  /** Adds text to the composer (after any draft) and puts the caret at the end. */
  const fillComposer = useCallback((text: string) => {
    setDraft((current) => appendToDraft(current, text));
    requestAnimationFrame(() => {
      const el = textareaRef.current;
      if (!el) return;
      el.focus();
      el.setSelectionRange(el.value.length, el.value.length);
    });
  }, []);
  const { openArtifact } = artifacts;
  const openArtifactId = artifacts.open?.id ?? null;
  const chatActions: ChatSurfaceActions = useMemo(
    () => ({ fillComposer, openArtifact, openArtifactId }),
    [fillComposer, openArtifact, openArtifactId],
  );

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

  const webSearch: ComposerWebSearch = {
    enabled: webSearchOn,
    available: webAvailable,
    reason: caps?.web_search?.reason ?? null,
    onToggle: (enabled) => setPreferences({ webSearch: enabled }),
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
      webSearch={webSearch}
      answerStyle={{
        value: preferences.style,
        onChange: (style) => setPreferences({ style }),
      }}
    />
  );

  const landing = conversationId === null && state.phase === "idle";

  return (
    <ChatSurfaceContext.Provider value={chatActions}>
      <div className="-m-4 flex h-[calc(100%+2rem)] min-h-0 sm:-m-8 sm:h-[calc(100%+4rem)]">
        <div className="flex min-w-0 flex-1 flex-col">
          <Suspense fallback={null}>
            <QuestionFromUrl
              ready={capabilities.isFetched && !askBlocked}
              onQuestion={onUrlQuestion}
            />
          </Suspense>
          <div data-testid="chat-header" className="flex h-12 shrink-0 items-center px-2 sm:px-3">
            <ModePicker value={preferences.mode} onChange={(mode) => setPreferences({ mode })} />
          </div>
          {landing ? (
            <section
              aria-label="New conversation"
              data-testid="ask-landing"
              className="flex min-h-0 flex-1 flex-col items-center justify-center overflow-y-auto px-4 pb-[max(2rem,12vh)] sm:px-6"
            >
              <div className={`flex w-full ${CHAT_COLUMN} flex-col gap-6`}>
                <div className="flex flex-col items-center gap-2 text-center">
                  <h1
                    className="animate-fade-rise text-display font-serif font-normal tracking-tight text-balance sm:text-[2.5rem]"
                    data-testid="ask-greeting"
                  >
                    {greeting(hour, name)}
                  </h1>
                  <p className="animate-fade-rise text-muted-foreground text-base [animation-delay:60ms]">
                    What can I help with?
                  </p>
                </div>
                {askBlocked ? <AskUnavailable reason={askCapability?.reason ?? null} /> : null}
                <div className="animate-fade-rise [animation-delay:120ms]">{composer}</div>
                <ul aria-label="Suggestions" className="grid gap-2 sm:grid-cols-2">
                  {STARTERS.map((starter, index) => {
                    const detail = STARTER_DETAILS[starter.label];
                    const Icon = detail?.icon;
                    const descriptionId = `starter-${index}-description`;
                    return (
                      <li
                        key={starter.label}
                        className="animate-fade-rise"
                        style={{ animationDelay: `${180 + index * 40}ms` }}
                      >
                        <button
                          type="button"
                          data-testid="starter-suggestion"
                          aria-label={starter.label}
                          aria-describedby={detail ? descriptionId : undefined}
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
                          className="group hover:bg-surface hover:border-border-strong focus-visible:ring-ring flex w-full items-center gap-3 rounded-2xl border bg-transparent p-3 text-left transition-colors duration-150 outline-none focus-visible:ring-2"
                        >
                          {Icon ? (
                            <span className="bg-muted text-foreground/70 flex size-8 shrink-0 items-center justify-center rounded-lg">
                              <Icon className="size-4" aria-hidden="true" />
                            </span>
                          ) : null}
                          <span className="flex min-w-0 flex-1 flex-col">
                            <span className="text-foreground text-sm font-medium">
                              {starter.label}
                            </span>
                            {detail ? (
                              <span
                                id={descriptionId}
                                className="text-muted-foreground truncate text-xs"
                              >
                                {detail.description}
                              </span>
                            ) : null}
                          </span>
                          <ArrowRight
                            className="text-muted-foreground size-4 shrink-0 opacity-0 transition-opacity duration-150 group-hover:opacity-100"
                            aria-hidden="true"
                          />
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
                  if (state.question) {
                    void send(state.question, state.conversationId ?? conversationId);
                  }
                }}
              />
              <div
                className={`before:from-background relative mx-auto flex w-full ${CHAT_COLUMN} flex-col gap-2 px-4 pb-4 before:pointer-events-none before:absolute before:inset-x-0 before:-top-8 before:h-8 before:bg-linear-to-t before:to-transparent sm:px-6 sm:pb-6`}
              >
                {askBlocked ? <AskUnavailable reason={askCapability?.reason ?? null} /> : null}
                {composer}
              </div>
            </section>
          )}
          {children}
        </div>
        {artifacts.open && artifacts.history ? (
          <ArtifactPane
            artifact={artifacts.open}
            history={artifacts.history}
            onSave={artifacts.save}
            onSelect={artifacts.select}
            onClose={artifacts.close}
            onAskAboutEdits={(artifact, history) => {
              fillComposer(editReference(artifact, currentVersion(history)));
              // Full screen on small screens: go back to the composer.
              if (window.matchMedia?.("(max-width: 767px)").matches) artifacts.close();
            }}
          />
        ) : null}
      </div>
      <SelectionToolbar onQuote={fillComposer} />
    </ChatSurfaceContext.Provider>
  );
}
