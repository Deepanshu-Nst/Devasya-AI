"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";

import { queryKeys } from "@/lib/query-keys";

import { PROBLEM_TEXT } from "../talk/messages";
import type { VoiceAckOutcome } from "../talk/protocol";
import { isSessionOpen, type TalkState } from "../talk/state";
import { useTalkSession } from "../talk/use-talk-session";
import { useWorkspaceScope } from "../workspace/use-workspace";
import { interpretMessage, matchVoiceReply, type RoutedMessage } from "./route-message";
import { useTitleRefresh } from "./use-title-refresh";

export const MIC_BLOCKED = "Microphone access is blocked. Allow it in your browser settings.";

/** One short sentence for a voice problem, shown under the composer. */
export function voiceProblemText(state: TalkState): string | null {
  if (!state.problem) return null;
  if (state.problem === "mic-denied") return MIC_BLOCKED;
  return `${PROBLEM_TEXT[state.problem].title}.`;
}

/**
 * Runs a confirmed spoken save or task. `text` is the confirmed (maybe corrected) text,
 * `original` what speech recognition heard. The outcome picks the sentence the server speaks.
 */
export type VoiceActionHandler = (
  route: Exclude<RoutedMessage, { kind: "ask" }>,
  text: string,
  original: string,
) => Promise<Extract<VoiceAckOutcome, "saved" | "task_started" | "failed">>;

/** A spoken save or task waiting for the user's confirm. At most one at a time. */
export interface PendingVoiceAction {
  utteranceId: string;
  transcript: string;
}

/** Holds the pending item outside React state: it is set from transcript and session events. */
function createPendingStore() {
  let value: PendingVoiceAction | null = null;
  const listeners = new Set<() => void>();
  return {
    get: () => value,
    set(next: PendingVoiceAction | null) {
      if (next === value) return;
      value = next;
      for (const listener of listeners) listener();
    },
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
  };
}

/**
 * Voice in the chat: the existing voice session, continuing the conversation on screen.
 * Every final transcript goes through `interpretMessage`, the same routing as typed
 * messages. Questions are answered by the server through the Ask pipeline (stored in the
 * conversation; here the thread is re-read so the turn appears). A save or a task never
 * runs straight from speech: it becomes `pending` until the user confirms, corrects,
 * answers instead or cancels it on screen.
 *
 * While something is pending, the session keeps listening:
 * - a spoken "cancel" / "no" / "never mind" cancels it ("Okay, I didn't do anything.");
 * - a spoken "yes" / "do it" is not a confirm: it is told to confirm on screen;
 * - a question is answered and the pending item stays;
 * - another save or task replaces the pending item (nothing ran for the first one).
 * When the session ends, a pending item is handed to `onUnconfirmed` (the composer
 * draft) so the words are not lost.
 */
export function useChatVoice({
  workspaceId,
  conversationId,
  onConversation,
  lastAnswer,
  onAction,
  onUnconfirmed,
}: {
  workspaceId: string;
  conversationId: string | null;
  onConversation: (conversationId: string) => void;
  lastAnswer: string | null;
  onAction: VoiceActionHandler;
  onUnconfirmed?: (transcript: string) => void;
}) {
  const scope = useWorkspaceScope();
  const queryClient = useQueryClient();
  const scheduleTitleRefresh = useTitleRefresh();
  const { controller, state } = useTalkSession(workspaceId);
  const handled = useRef(new Set<number>());
  const routed = useRef(new Set<string>());
  const [store] = useState(createPendingStore);
  const pending = useSyncExternalStore(store.subscribe, store.get, store.get);
  const setPending = store.set;
  const onActionRef = useRef(onAction);
  const onUnconfirmedRef = useRef(onUnconfirmed);
  const lastAnswerRef = useRef(lastAnswer);
  const routeConversation = useRef(conversationId);
  const onConversationRef = useRef(onConversation);
  useEffect(() => {
    onConversationRef.current = onConversation;
    onActionRef.current = onAction;
    onUnconfirmedRef.current = onUnconfirmed;
    lastAnswerRef.current = lastAnswer;
    routeConversation.current = conversationId;
  });

  const open = state.status !== "idle";

  // Finished turns: re-read the thread and the conversation list.
  useEffect(() => {
    if (!scope) return;
    for (const turn of state.turns) {
      if (handled.current.has(turn.turnId)) continue;
      if (turn.status !== "done" && turn.status !== "interrupted") continue;
      handled.current.add(turn.turnId);
      const id = turn.conversationId ?? state.conversationId;
      void queryClient.invalidateQueries({
        queryKey: queryKeys.conversations(scope.userId, scope.workspaceId),
      });
      if (id) {
        void queryClient.invalidateQueries({
          queryKey: queryKeys.conversation(scope.userId, scope.workspaceId, id),
        });
        if (routeConversation.current === null) {
          onConversationRef.current(id);
          // A voice turn started this conversation: its generated title lands shortly after.
          if (turn.status === "done") scheduleTitleRefresh(id);
        }
      }
    }
  }, [state.turns, state.conversationId, queryClient, scope, scheduleTitleRefresh]);

  /** Answers through the voice Ask pipeline; a spoken turn still running is stopped first. */
  const answer = useCallback(
    (utteranceId: string, text: string) => {
      if (controller.getSnapshot().currentTurnId !== null) controller.interrupt();
      controller.answerUtterance(utteranceId, text);
    },
    [controller],
  );

  // Each new final transcript is routed once, like a typed message.
  useEffect(() => {
    for (const [utteranceId, text] of Object.entries(state.utterances)) {
      if (routed.current.has(utteranceId)) continue;
      routed.current.add(utteranceId);
      if (store.get()) {
        const reply = matchVoiceReply(text);
        if (reply === "cancel") {
          setPending(null);
          controller.acknowledge(utteranceId, "cancelled");
          continue;
        }
        if (reply === "confirm") {
          controller.acknowledge(utteranceId, "confirm_on_screen");
          continue;
        }
      }
      const { route } = interpretMessage(text, { lastAnswer: lastAnswerRef.current }, "voice");
      if (route.kind === "ask") {
        controller.answerUtterance(utteranceId, text);
        continue;
      }
      setPending({ utteranceId, transcript: text });
      controller.acknowledge(utteranceId, "confirm_on_screen");
    }
  }, [state.utterances, controller, store, setPending]);

  // A session that ended (or failed) can't confirm by voice: keep the words in the draft.
  useEffect(() => {
    const lost = store.get();
    if (open || !lost) return;
    setPending(null);
    onUnconfirmedRef.current?.(lost.transcript);
  }, [open, store, setPending]);

  const confirm = useCallback(
    (text: string) => {
      const current = store.get();
      const trimmed = text.trim();
      if (!current || !trimmed) return;
      setPending(null);
      const { route } = interpretMessage(trimmed, { lastAnswer: lastAnswerRef.current }, "voice");
      if (route.kind === "ask") {
        answer(current.utteranceId, trimmed);
        return;
      }
      void onActionRef.current(route, trimmed, current.transcript).then(
        (outcome) => controller.acknowledge(current.utteranceId, outcome),
        () => controller.acknowledge(current.utteranceId, "failed"),
      );
    },
    [answer, controller, store, setPending],
  );

  const answerInstead = useCallback(
    (text: string) => {
      const current = store.get();
      if (!current) return;
      setPending(null);
      answer(current.utteranceId, text.trim() || current.transcript);
    },
    [answer, store, setPending],
  );

  const cancel = useCallback(() => {
    const current = store.get();
    if (!current) return;
    setPending(null);
    controller.acknowledge(current.utteranceId, "cancelled");
  }, [controller, store, setPending]);

  // Opening another conversation ends a session that belongs to a different one.
  useEffect(() => {
    if (!isSessionOpen(controller.getSnapshot().status)) return;
    const sessionConversation = controller.getSnapshot().conversationId;
    if (sessionConversation !== null && sessionConversation !== conversationId) controller.stop();
  }, [conversationId, controller]);

  const start = useCallback(() => {
    handled.current = new Set();
    routed.current = new Set();
    setPending(null);
    void controller.start({ mode: "ask", voice: null, conversationId, clientRouting: true });
  }, [controller, conversationId, setPending]);

  return {
    pending,
    confirm,
    answerInstead,
    cancel,
    state,
    open,
    start,
    end: useCallback(() => controller.stop(), [controller]),
    stopSpeaking: useCallback(() => controller.interrupt(), [controller]),
    problem: voiceProblemText(state),
  };
}
