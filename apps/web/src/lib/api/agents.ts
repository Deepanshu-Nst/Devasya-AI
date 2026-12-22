import { env } from "@/lib/env";
import { readSse } from "@/lib/sse";
import { getBrowserSupabase } from "@/lib/supabase/client";

import { api, apiUrl } from "./client";
import {
  agentRunDetailSchema,
  agentRunPageSchema,
  agentRunSchema,
  agentSseDataSchema,
  type AgentRun,
  type AgentRunDetail,
  type AgentRunEvent,
  type Workflow,
} from "./agents-schemas";
import { ApiError, kindForStatus } from "./errors";
import { apiErrorEnvelopeSchema } from "./schemas";

export function listAgentRuns(workspaceId: string, cursor: string | null, signal?: AbortSignal) {
  return api.request({
    path: `/workspaces/${workspaceId}/agent/runs`,
    query: { limit: 30, cursor },
    schema: agentRunPageSchema,
    signal,
  });
}

export interface CreateRunInput {
  request: string;
  idempotencyKey: string;
  workflow?: Workflow;
  pageId?: string | null;
  /** V0/V1: the chat conversation the task was started from. */
  conversationId?: string | null;
}

export function createAgentRun(workspaceId: string, input: CreateRunInput): Promise<AgentRun> {
  const body: Record<string, unknown> = {
    request: input.request,
    idempotency_key: input.idempotencyKey,
  };
  // M4 clients sent neither field; omitting them keeps the server default ("delegate").
  if (input.workflow && input.workflow !== "delegate") body.workflow = input.workflow;
  if (input.pageId) body.page_id = input.pageId;
  if (input.conversationId) body.conversation_id = input.conversationId;
  return api.request({
    method: "POST",
    path: `/workspaces/${workspaceId}/agent/runs`,
    body,
    schema: agentRunSchema,
  });
}

export function getAgentRun(
  workspaceId: string,
  runId: string,
  signal?: AbortSignal,
): Promise<AgentRunDetail> {
  return api.request({
    path: `/workspaces/${workspaceId}/agent/runs/${runId}`,
    schema: agentRunDetailSchema,
    signal,
  });
}

export function cancelAgentRun(workspaceId: string, runId: string): Promise<AgentRun> {
  return api.request({
    method: "POST",
    path: `/workspaces/${workspaceId}/agent/runs/${runId}/cancel`,
    schema: agentRunSchema,
  });
}

export function retryAgentRun(workspaceId: string, runId: string): Promise<AgentRun> {
  return api.request({
    method: "POST",
    path: `/workspaces/${workspaceId}/agent/runs/${runId}/retry`,
    schema: agentRunSchema,
  });
}

/** A fresh key per user submission; reused only for resubmitting the same attempt. */
export function newIdempotencyKey(): string {
  return `web-${crypto.randomUUID()}`;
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

async function openEvents(
  workspaceId: string,
  runId: string,
  afterSeq: number,
  signal: AbortSignal,
): Promise<Response> {
  const url = apiUrl(
    env.NEXT_PUBLIC_API_BASE_URL,
    `/workspaces/${workspaceId}/agent/runs/${runId}/events`,
    { after_seq: afterSeq },
  );
  const send = async (token: string | null) => {
    const headers: Record<string, string> = { Accept: "text/event-stream" };
    if (token) headers.Authorization = `Bearer ${token}`;
    try {
      return await fetch(url, { method: "GET", headers, cache: "no-store", signal });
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
  if (!response.ok) throw await toHttpError(response);
  if (!response.body) throw new ApiError("The API sent no stream", "invalid-response");
  return response;
}

/**
 * Real progress events of a run (SSE). Ends when the server closes the stream, which it does
 * after a terminal status. Only events the server persisted are yielded.
 */
export async function* streamRunEvents(
  workspaceId: string,
  runId: string,
  afterSeq: number,
  signal: AbortSignal,
): AsyncGenerator<AgentRunEvent, void, void> {
  const response = await openEvents(workspaceId, runId, afterSeq, signal);
  const contentType = response.headers.get("content-type") ?? "";
  if (!contentType.includes("text/event-stream")) {
    throw new ApiError("The API did not send an event stream", "invalid-response");
  }
  for await (const message of readSse(response.body!, signal)) {
    let json: unknown;
    try {
      json = JSON.parse(message.data);
    } catch (cause) {
      throw new ApiError("Malformed stream event", "invalid-response", { cause });
    }
    const parsed = agentSseDataSchema.safeParse(json);
    if (!parsed.success) {
      throw new ApiError("Unexpected stream event", "invalid-response", { cause: parsed.error });
    }
    yield parsed.data;
  }
}
