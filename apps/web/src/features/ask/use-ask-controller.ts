"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useReducer, useRef, useState } from "react";

import { streamAsk, type AskMode, type AskStyle } from "@/lib/api/ask";
import { isApiError } from "@/lib/api/errors";
import type { AskGraph } from "@/lib/api/graph-schemas";
import { queryKeys } from "@/lib/query-keys";

import { useWorkspaceScope } from "../workspace/use-workspace";
import { registerStream } from "./active-streams";
import { askErrorMessage } from "./messages";
import { IDLE, streamReducer } from "./stream-state";
import { useTitleRefresh } from "./use-title-refresh";

export const ASK_MAX_QUESTION_CHARS = 2000;

/** Answer options read when a question is sent (mode, writing style, web search). */
export interface AskOptions {
  mode?: AskMode;
  style?: AskStyle;
  webSearch?: boolean;
}

/**
 * Runs one Ask request at a time over fetch + SSE. `onConversation` fires as soon as the
 * server created/confirmed the conversation (the URL is updated there).
 */
export function useAskController(
  onConversation: (conversationId: string) => void,
  getOptions?: () => AskOptions,
) {
  const scope = useWorkspaceScope();
  const queryClient = useQueryClient();
  const scheduleTitleRefresh = useTitleRefresh();
  const [state, dispatch] = useReducer(streamReducer, IDLE);
  // Graph context of answers streamed in this session, by assistant message id, so the
  // panel stays after the stored message replaces the stream.
  const [graphs, setGraphs] = useState<Readonly<Record<string, AskGraph>>>({});
  const abortRef = useRef<AbortController | null>(null);
  const onConversationRef = useRef(onConversation);
  const getOptionsRef = useRef(getOptions);
  useEffect(() => {
    onConversationRef.current = onConversation;
    getOptionsRef.current = getOptions;
  });

  const refresh = useCallback(
    async (conversationId: string | null) => {
      if (!scope) return;
      await queryClient.invalidateQueries({
        queryKey: queryKeys.conversations(scope.userId, scope.workspaceId),
      });
      if (conversationId) {
        await queryClient.invalidateQueries({
          queryKey: queryKeys.conversation(scope.userId, scope.workspaceId, conversationId),
        });
      }
    },
    [queryClient, scope],
  );

  const send = useCallback(
    async (question: string, conversationId: string | null, useGraph?: boolean | null) => {
      if (!scope || abortRef.current) return;
      const controller = new AbortController();
      abortRef.current = controller;
      const unregister = registerStream(controller);
      dispatch({ type: "start", question, conversationId });
      let knownId = conversationId;
      let assistantId: string | null = null;
      let finished = false;
      let answered = false;
      const options = getOptionsRef.current?.() ?? {};
      try {
        for await (const event of streamAsk(
          scope.workspaceId,
          { question, conversationId: conversationId ?? undefined, useGraph, ...options },
          controller.signal,
        )) {
          if (event.type === "conversation") {
            knownId = event.data.conversation_id;
            assistantId = event.data.assistant_message_id;
            onConversationRef.current(knownId);
          }
          if (event.type === "graph" && assistantId) {
            const id = assistantId;
            setGraphs((current) => ({ ...current, [id]: event.data }));
          }
          dispatch({ type: "event", event });
          if (event.type === "done" || event.type === "error") finished = true;
          if (event.type === "done") answered = true;
        }
        if (!finished) {
          // Aborting ends the reader quietly (no throw), so check the signal first.
          if (controller.signal.aborted) dispatch({ type: "stopped" });
          else dispatch({ type: "failed", code: "stream_interrupted", message: "" });
        }
      } catch (error) {
        if (controller.signal.aborted) {
          dispatch({ type: "stopped" });
        } else {
          dispatch({
            type: "failed",
            code:
              (error as { code?: string }).code ??
              (isApiError(error, "network") ? "network_error" : "ask_failed"),
            message: askErrorMessage(error),
          });
        }
      } finally {
        unregister();
        abortRef.current = null;
        // The server records cancellation shortly after the disconnect.
        if (controller.signal.aborted) await new Promise((r) => setTimeout(r, 700));
        await refresh(knownId).catch(() => undefined);
        // First answer of a new conversation: its generated title lands shortly after.
        if (answered && !conversationId && knownId) scheduleTitleRefresh(knownId);
        // Keep the final answer / error on screen until the stored message replaces it.
        dispatch({ type: "settled" });
      }
    },
    [scope, refresh, scheduleTitleRefresh],
  );

  const stop = useCallback(() => abortRef.current?.abort(), []);
  const reset = useCallback(() => dispatch({ type: "reset" }), []);

  useEffect(
    () => () => {
      abortRef.current?.abort();
    },
    [],
  );

  return { state, graphs, send, stop, reset };
}
