"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef } from "react";

import { queryKeys } from "@/lib/query-keys";

import { PROBLEM_TEXT } from "../talk/messages";
import { isSessionOpen, type TalkState } from "../talk/state";
import { useTalkSession } from "../talk/use-talk-session";
import { useWorkspaceScope } from "../workspace/use-workspace";

export const MIC_BLOCKED = "Microphone access is blocked. Allow it in your browser settings.";

/** One short sentence for a voice problem, shown under the composer. */
export function voiceProblemText(state: TalkState): string | null {
  if (!state.problem) return null;
  if (state.problem === "mic-denied") return MIC_BLOCKED;
  return `${PROBLEM_TEXT[state.problem].title}.`;
}

/**
 * Voice in the chat: the existing voice session in "ask" mode, continuing the conversation
 * on screen. Each finished turn is stored by the server in that conversation through the
 * same Ask pipeline; here the thread is re-read so the turn appears.
 */
export function useChatVoice({
  workspaceId,
  conversationId,
  onConversation,
}: {
  workspaceId: string;
  conversationId: string | null;
  onConversation: (conversationId: string) => void;
}) {
  const scope = useWorkspaceScope();
  const queryClient = useQueryClient();
  const { controller, state } = useTalkSession(workspaceId);
  const handled = useRef(new Set<number>());
  const routeConversation = useRef(conversationId);
  const onConversationRef = useRef(onConversation);
  useEffect(() => {
    onConversationRef.current = onConversation;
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
        if (routeConversation.current === null) onConversationRef.current(id);
      }
    }
  }, [state.turns, state.conversationId, queryClient, scope]);

  // Opening another conversation ends a session that belongs to a different one.
  useEffect(() => {
    if (!isSessionOpen(controller.getSnapshot().status)) return;
    const sessionConversation = controller.getSnapshot().conversationId;
    if (sessionConversation !== null && sessionConversation !== conversationId) controller.stop();
  }, [conversationId, controller]);

  const start = useCallback(() => {
    handled.current = new Set();
    void controller.start({ mode: "ask", voice: null, conversationId });
  }, [controller, conversationId]);

  return {
    state,
    open,
    start,
    end: useCallback(() => controller.stop(), [controller]),
    stopSpeaking: useCallback(() => controller.interrupt(), [controller]),
    problem: voiceProblemText(state),
  };
}
