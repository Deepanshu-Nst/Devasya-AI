import { env } from "@/lib/env";
import { readSse } from "@/lib/sse";
import { getBrowserSupabase } from "@/lib/supabase/client";

import { api, apiUrl } from "./client";
import {
  askEventSchemas,
  conversationDetailSchema,
  conversationPageSchema,
  conversationActionResultSchema,
  conversationSummarySchema,
  type AskEvent,
  type ConversationActionResult,
  type ConversationDetail,
  type ConversationSummary,
} from "./ask-schemas";
import { ApiError, kindForStatus } from "./errors";
import { apiErrorEnvelopeSchema } from "./schemas";

export function listConversations(
  workspaceId: string,
  cursor: string | null,
  signal?: AbortSignal,
) {
  return api.request({
    path: `/workspaces/${workspaceId}/conversations`,
    query: { limit: 30, cursor },
    schema: conversationPageSchema,
    signal,
  });
}

export function createConversation(
  workspaceId: string,
  title?: string,
): Promise<ConversationSummary> {
  return api.request({
    method: "POST",
    path: `/workspaces/${workspaceId}/conversations`,
    body: title ? { title } : {},
    schema: conversationSummarySchema,
  });
}

export function getConversation(
  workspaceId: string,
  conversationId: string,
  signal?: AbortSignal,
): Promise<ConversationDetail> {
  return api.request({
    path: `/workspaces/${workspaceId}/conversations/${conversationId}`,
    schema: conversationDetailSchema,
    signal,
  });
}

export function deleteConversation(workspaceId: string, conversationId: string): Promise<void> {
  return api.request({
    method: "DELETE",
    path: `/workspaces/${workspaceId}/conversations/${conversationId}`,
    schema: null,
  });
}

async function accessToken(refresh: boolean): Promise<string | null> {
  const auth = getBrowserSupabase().auth;
  const result = refresh ? await auth.refreshSession() : await auth.getSession();
  return result.data.session?.access_token ?? null;
}

async function toHttpError(response: Response): Promise<ApiError> {
  let code: string | undefined;
  let message = `API responded with HTTP ${response.status}`;
  try {
    const parsed = apiErrorEnvelopeSchema.safeParse(await response.json());
    if (parsed.success) {
      code = parsed.data.error.code;
      message = parsed.data.error.message ?? message;
    }
  } catch {
    // Non-JSON body: keep the generic message.
  }
  return new ApiError(message, kindForStatus(response.status), {
    status: response.status,
    ...(code ? { code } : {}),
  });
}

/** How the answer is produced. Server default: "auto". */
export type AskMode = "auto" | "fast" | "deep";
/** How the answer is written. Server default: "default". */
export type AskStyle = "default" | "concise" | "formal" | "explanatory";

interface AskBody {
  question: string;
  conversation_id?: string;
  use_graph?: boolean;
  web_search?: boolean;
  mode?: AskMode;
  style?: AskStyle;
}

/**
 * The request body. Answer options are sent only when they differ from the server defaults,
 * so a request with default options is the same as before the options existed.
 */
export function askRequestBody(input: AskInput): AskBody {
  return {
    question: input.question,
    ...(input.conversationId ? { conversation_id: input.conversationId } : {}),
    ...(typeof input.useGraph === "boolean" ? { use_graph: input.useGraph } : {}),
    ...(input.webSearch ? { web_search: true } : {}),
    ...(input.mode && input.mode !== "auto" ? { mode: input.mode } : {}),
    ...(input.style && input.style !== "default" ? { style: input.style } : {}),
  };
}

function withoutAnswerOptions(body: AskBody): AskBody | null {
  const { mode, style, ...rest } = body;
  return mode || style ? rest : null;
}

async function openStream(
  workspaceId: string,
  body: AskBody,
  signal: AbortSignal,
): Promise<Response> {
  const url = apiUrl(env.NEXT_PUBLIC_API_BASE_URL, `/workspaces/${workspaceId}/ask`);
  const send = async (token: string | null) => {
    const headers: Record<string, string> = {
      Accept: "text/event-stream",
      "Content-Type": "application/json",
    };
    if (token) headers.Authorization = `Bearer ${token}`;
    try {
      return await fetch(url, {
        method: "POST",
        headers,
        body: JSON.stringify(body),
        cache: "no-store",
        signal,
      });
    } catch (cause) {
      if (cause instanceof DOMException && cause.name === "AbortError") throw cause;
      throw new ApiError("Could not reach the API", "network", { cause });
    }
  };
  let response = await send(await accessToken(false));
  if (response.status === 401) {
    const refreshed = await accessToken(true).catch(() => null);
    if (refreshed) response = await send(refreshed);
  }
  // A server without answer options rejects the unknown fields (422): ask once more without
  // mode and style so the question is still answered.
  const fallback = response.status === 422 ? withoutAnswerOptions(body) : null;
  if (fallback) return openStream(workspaceId, fallback, signal);
  if (!response.ok) throw await toHttpError(response);
  if (!response.body) throw new ApiError("The API sent no stream", "invalid-response");
  return response;
}

/**
 * Ask a question and stream the answer. Yields validated events; unknown event names are
 * skipped. Pre-stream failures (401/404/422/429/503) throw an ApiError before any event.
 * Aborting `signal` ends the stream (the server then marks the answer cancelled).
 */
export interface AskInput {
  question: string;
  conversationId?: string | undefined;
  /** null/undefined: the server default (GRAPH_RAG_ENABLED) applies. */
  useGraph?: boolean | null | undefined;
  /** Search the web as well as the workspace (only when the server offers it). */
  webSearch?: boolean | undefined;
  mode?: AskMode | undefined;
  style?: AskStyle | undefined;
}

export async function* streamAsk(
  workspaceId: string,
  input: AskInput,
  signal: AbortSignal,
): AsyncGenerator<AskEvent, void, void> {
  const response = await openStream(workspaceId, askRequestBody(input), signal);
  const contentType = response.headers.get("content-type") ?? "";
  if (!contentType.includes("text/event-stream")) {
    throw new ApiError("The API did not send an event stream", "invalid-response");
  }
  for await (const message of readSse(response.body!, signal)) {
    const type = message.event;
    if (!(type in askEventSchemas)) continue;
    let json: unknown;
    try {
      json = JSON.parse(message.data);
    } catch (cause) {
      throw new ApiError("Malformed stream event", "invalid-response", { cause });
    }
    const schema = askEventSchemas[type as keyof typeof askEventSchemas];
    const parsed = schema.safeParse(json);
    if (!parsed.success) {
      throw new ApiError("Unexpected stream event", "invalid-response", { cause: parsed.error });
    }
    yield { type, data: parsed.data } as AskEvent;
  }
}

export type RecordActionInput = {
  conversationId: string | null;
  text: string;
  /** What speech recognition heard, when the user corrected it before confirming. */
  originalText?: string;
} & ({ action: "capture"; pageId: string } | { action: "task"; runId: string });

/**
 * V0/V1: records a capture or a started task in a conversation (a new one when
 * `conversationId` is null). The server writes the assistant line from stored titles.
 */
export function recordConversationAction(
  workspaceId: string,
  input: RecordActionInput,
): Promise<ConversationActionResult> {
  return api.request({
    method: "POST",
    path: `/workspaces/${workspaceId}/conversations/actions`,
    body: {
      ...(input.conversationId ? { conversation_id: input.conversationId } : {}),
      text: input.text,
      ...(input.originalText && input.originalText !== input.text
        ? { original_text: input.originalText }
        : {}),
      action: input.action,
      ...(input.action === "capture" ? { page_id: input.pageId } : { run_id: input.runId }),
    },
    schema: conversationActionResultSchema,
  });
}
