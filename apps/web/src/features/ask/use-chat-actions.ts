"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useRef, useState } from "react";

import { newIdempotencyKey } from "@/lib/api/agents";
import { recordConversationAction, type RecordActionInput } from "@/lib/api/ask";
import type { CaptureInput } from "@/lib/api/captures";
import type { Capabilities } from "@/lib/api/capabilities";
import { isApiError } from "@/lib/api/errors";
import { queryKeys } from "@/lib/query-keys";

import { delegateErrorMessage } from "../delegate/messages";
import { useCreateRun } from "../delegate/use-delegate";
import {
  captureErrorMessage,
  captureFileRoute,
  formatForText,
  readCaptureFile,
} from "../inbox/capture";
import { useCapture, useUploadCapture } from "../inbox/use-capture";
import { routeTask } from "../workflows/route-task";
import { canEditRole, useWorkspaceScope } from "../workspace/use-workspace";

export const VIEWER_REASON = "You have view-only access to this workspace.";
/**
 * Viewers may start tasks, but those tasks are read-only: the server never offers a viewer's
 * task any tool that proposes changes, and only editors can approve one (G3).
 */
export const VIEWER_TASK_NOTE =
  "View-only access: Devasya can look things up and answer, but won't propose changes.";
/** The server keeps at most this much of the user's words for an action line. */
const MAX_ACTION_TEXT = 2000;
const NOT_RECORDED = "It was done, but couldn't be added to this conversation.";

function clipText(text: string): string {
  const trimmed = text.trim();
  return trimmed.length <= MAX_ACTION_TEXT
    ? trimmed
    : `${trimmed.slice(0, MAX_ACTION_TEXT - 1).trimEnd()}…`;
}

/** Plain words for a task that couldn't start (no "agent" or "run" wording). */
export function taskErrorMessage(error: unknown, capabilities?: Capabilities): string {
  if (isApiError(error)) {
    if (error.code === "agent_not_configured") {
      return capabilities?.delegate.reason ?? "Devasya can't take on tasks on this server yet.";
    }
    if (error.code === "too_many_active_runs") {
      return "You already have several tasks in progress. Wait for one to finish and try again.";
    }
    if (error.kind === "forbidden") return "You can't start tasks in this workspace.";
    if (error.kind === "validation") {
      return "Check the task text (up to 4,000 characters) and try again.";
    }
  }
  return delegateErrorMessage(error);
}

/**
 * Why the user can't save pages or start tasks here, or null when they can. Viewers can't
 * save pages; they can start tasks, which stay read-only (see VIEWER_TASK_NOTE).
 */
export function actionBlocker(
  kind: "capture" | "delegate",
  role: "owner" | "editor" | "viewer" | null,
  capabilities: Capabilities | undefined,
): string | null {
  if (kind === "capture" && role !== null && !canEditRole(role)) return VIEWER_REASON;
  const capability = capabilities?.[kind];
  // Unknown (still loading) never blocks: the server still rejects what it can't do.
  if (!capability || capability.available) return null;
  return (
    capability.reason ??
    (kind === "capture"
      ? "Saving pages isn't available right now."
      : "Devasya can't take on tasks right now.")
  );
}

/**
 * Runs the non-question routes of the chat composer (save a page, start a task, attach a
 * file) and records each one in the conversation, so it shows in the thread and in history.
 */
export function useChatActions({
  conversationId,
  capabilities,
  onConversation,
}: {
  conversationId: string | null;
  capabilities: Capabilities | undefined;
  onConversation: (conversationId: string) => void;
}) {
  const scope = useWorkspaceScope();
  const queryClient = useQueryClient();
  const capture = useCapture();
  const upload = useUploadCapture();
  const createRun = useCreateRun();
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const runKey = useRef<{ identity: string; key: string } | null>(null);

  const refresh = useCallback(
    async (id: string) => {
      if (!scope) return;
      await Promise.all([
        queryClient.invalidateQueries({
          queryKey: queryKeys.conversations(scope.userId, scope.workspaceId),
        }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.conversation(scope.userId, scope.workspaceId, id),
        }),
      ]);
    },
    [queryClient, scope],
  );

  const record = useCallback(
    async (input: RecordActionInput): Promise<boolean> => {
      if (!scope) return false;
      try {
        const result = await recordConversationAction(scope.workspaceId, {
          ...input,
          text: clipText(input.text),
          ...(input.originalText ? { originalText: clipText(input.originalText) } : {}),
        });
        await refresh(result.conversation_id);
        if (result.conversation_id !== conversationId) onConversation(result.conversation_id);
        return true;
      } catch {
        setError(NOT_RECORDED);
        return false;
      }
    },
    [scope, refresh, conversationId, onConversation],
  );

  const role = scope?.role ?? null;

  /** Runs `save` (a capture or an upload) and records the new page in the conversation. */
  const savePage = useCallback(
    async (
      save: () => Promise<{ page_id: string; truncated?: boolean }>,
      text: string,
      originalText?: string,
    ): Promise<boolean> => {
      setError(null);
      const blocked = actionBlocker("capture", role, capabilities);
      if (blocked) {
        setError(blocked);
        return false;
      }
      setPending(true);
      try {
        const result = await save();
        await record({
          conversationId,
          text: result.truncated ? `${text} (long file: only the first part was saved)` : text,
          action: "capture",
          pageId: result.page_id,
          ...(originalText ? { originalText } : {}),
        });
        return true;
      } catch (cause) {
        setError(captureErrorMessage(cause));
        return false;
      } finally {
        setPending(false);
      }
    },
    [role, capabilities, record, conversationId],
  );

  const saveCapture = useCallback(
    (input: CaptureInput, text: string, originalText?: string): Promise<boolean> =>
      savePage(() => capture.mutateAsync(input), text, originalText),
    [savePage, capture],
  );

  /**
   * Saves typed text (or the last answer) as a page. `originalText` is what speech
   * recognition heard when the user corrected it before confirming.
   */
  const saveText = useCallback(
    (content: string, text: string, originalText?: string) =>
      saveCapture({ content, format: formatForText(content), source: "note" }, text, originalText),
    [saveCapture],
  );

  /**
   * Text and Markdown files are read here and saved as text; PDF, Word, CSV and HTML files
   * are uploaded and the server extracts their text. Either way the action is recorded as
   * "Attached <name>".
   */
  const attachFile = useCallback(
    async (file: File): Promise<boolean> => {
      setError(null);
      let read;
      try {
        if (captureFileRoute(file) === "upload") {
          return await savePage(() => upload.mutateAsync(file), `Attached ${file.name}`);
        }
        read = await readCaptureFile(file);
      } catch (cause) {
        setError(captureErrorMessage(cause));
        return false;
      }
      return saveCapture(
        {
          content: read.content,
          title: read.title,
          format: read.format,
          source: "file",
          file_name: read.fileName,
        },
        `Attached ${read.fileName}`,
      );
    },
    [saveCapture, savePage, upload],
  );

  /**
   * Starts a task; `text` is what the user typed (or confirmed), `request` may carry quoted
   * context, `originalText` is what speech recognition heard if the user corrected it.
   */
  const startTask = useCallback(
    async (text: string, request: string, originalText?: string): Promise<boolean> => {
      setError(null);
      const blocked = actionBlocker("delegate", role, capabilities);
      if (blocked) {
        setError(blocked);
        return false;
      }
      // The workflow is chosen from the user's words, never from the quoted context.
      const decision = routeTask(text);
      const identity = `${decision.workflow}\u0000${conversationId ?? ""}\u0000${request}`;
      // Resubmitting the same attempt (after a network error) reuses its key.
      if (runKey.current?.identity !== identity) {
        runKey.current = { identity, key: newIdempotencyKey() };
      }
      setPending(true);
      try {
        const run = await createRun.mutateAsync({
          request,
          idempotencyKey: runKey.current.key,
          workflow: decision.workflow,
          conversationId,
        });
        runKey.current = null;
        await record({
          conversationId,
          text,
          action: "task",
          runId: run.id,
          ...(originalText ? { originalText } : {}),
        });
        return true;
      } catch (cause) {
        setError(taskErrorMessage(cause, capabilities));
        return false;
      } finally {
        setPending(false);
      }
    },
    [role, capabilities, createRun, record, conversationId],
  );

  return {
    error,
    setError,
    clearError: useCallback(() => setError(null), []),
    pending,
    saveText,
    attachFile,
    startTask,
  };
}
