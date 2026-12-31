import type { z } from "zod";

import { env } from "@/lib/env";
import { getBrowserSupabase } from "@/lib/supabase/client";

import { ApiError, kindForStatus } from "./errors";
import { apiErrorEnvelopeSchema } from "./schemas";

export type HttpMethod = "GET" | "POST" | "PATCH" | "DELETE";

export interface ApiRequest<S extends z.ZodType | null> {
  method?: HttpMethod;
  /** Path below /api/v1, starting with "/". */
  path: string;
  query?: Record<string, string | number | null | undefined>;
  body?: unknown;
  /** Non-JSON body (e.g. an uploaded file), sent as-is with its own Content-Type. */
  rawBody?: { data: Blob; contentType: string };
  /** Response schema. `null` means "expect no body" (204). */
  schema: S;
  signal?: AbortSignal | undefined;
}

export interface ApiClientDeps {
  baseUrl: string;
  /** Current access token, refreshed by the auth client if needed. */
  getAccessToken: () => Promise<string | null>;
  /** Force a token refresh; resolves with the new token or null when impossible. */
  refreshAccessToken: () => Promise<string | null>;
  /** Called when the session cannot be recovered (second 401). */
  onAuthFailure: () => void;
  fetchImpl?: typeof fetch;
}

export interface ApiClient {
  request<S extends z.ZodType>(req: ApiRequest<S>): Promise<z.infer<S>>;
  request(req: ApiRequest<null>): Promise<void>;
}

export function apiUrl(baseUrl: string, path: string, query?: ApiRequest<null>["query"]): string {
  const url = new URL(`${baseUrl.replace(/\/+$/, "")}/api/v1${path}`);
  for (const [key, value] of Object.entries(query ?? {})) {
    if (value !== null && value !== undefined) url.searchParams.set(key, String(value));
  }
  return url.toString();
}

async function toHttpError(response: Response): Promise<ApiError> {
  let code: string | undefined;
  let message = `API responded with HTTP ${response.status}`;
  let requestId: string | undefined;
  try {
    const parsed = apiErrorEnvelopeSchema.safeParse(await response.json());
    if (parsed.success) {
      code = parsed.data.error.code;
      message = parsed.data.error.message ?? message;
      requestId = parsed.data.error.request_id ?? undefined;
    }
  } catch {
    // Non-JSON error body: keep the generic message.
  }
  const options: { status: number; code?: string; requestId?: string } = {
    status: response.status,
  };
  if (code) options.code = code;
  if (requestId) options.requestId = requestId;
  return new ApiError(message, kindForStatus(response.status), options);
}

export function createApiClient(deps: ApiClientDeps): ApiClient {
  const doFetch = deps.fetchImpl ?? ((...args: Parameters<typeof fetch>) => fetch(...args));

  async function send(req: ApiRequest<z.ZodType | null>, token: string | null): Promise<Response> {
    const headers: Record<string, string> = { Accept: "application/json" };
    if (token) headers.Authorization = `Bearer ${token}`;
    let body: BodyInit | undefined;
    if (req.rawBody) {
      headers["Content-Type"] = req.rawBody.contentType;
      body = req.rawBody.data;
    } else if (req.body !== undefined) {
      headers["Content-Type"] = "application/json";
      body = JSON.stringify(req.body);
    }
    try {
      return await doFetch(apiUrl(deps.baseUrl, req.path, req.query), {
        method: req.method ?? "GET",
        headers,
        body,
        cache: "no-store",
        signal: req.signal,
      });
    } catch (cause) {
      if (cause instanceof DOMException && cause.name === "AbortError") throw cause;
      throw new ApiError("Could not reach the API", "network", { cause });
    }
  }

  async function request(req: ApiRequest<z.ZodType | null>): Promise<unknown> {
    let response = await send(req, await deps.getAccessToken());

    if (response.status === 401) {
      // Refresh once; a second 401 means the session is gone.
      const refreshed = await deps.refreshAccessToken().catch(() => null);
      if (refreshed) response = await send(req, refreshed);
      if (!refreshed || response.status === 401) {
        deps.onAuthFailure();
        throw new ApiError("Your session has expired", "unauthorized", { status: 401 });
      }
    }

    if (!response.ok) throw await toHttpError(response);
    if (req.schema === null) return undefined;

    let body: unknown;
    try {
      body = await response.json();
    } catch (cause) {
      throw new ApiError("API returned a non-JSON response", "invalid-response", {
        status: response.status,
        cause,
      });
    }
    const parsed = req.schema.safeParse(body);
    if (!parsed.success) {
      throw new ApiError("API response did not match the expected shape", "invalid-response", {
        status: response.status,
        cause: parsed.error,
      });
    }
    return parsed.data;
  }

  return { request } as ApiClient;
}

/** The app-wide client: bearer token from the browser Supabase session, per request. */
export const api: ApiClient = createApiClient({
  baseUrl: env.NEXT_PUBLIC_API_BASE_URL,
  getAccessToken: async () =>
    (await getBrowserSupabase().auth.getSession()).data.session?.access_token ?? null,
  refreshAccessToken: async () =>
    (await getBrowserSupabase().auth.refreshSession()).data.session?.access_token ?? null,
  onAuthFailure: () => {
    if (typeof window !== "undefined") window.location.replace("/sign-in?notice=session-expired");
  },
});
