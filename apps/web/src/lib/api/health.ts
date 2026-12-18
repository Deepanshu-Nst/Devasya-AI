import { z } from "zod";

import { env } from "@/lib/env";

export const healthResponseSchema = z.object({
  status: z.string(),
  service: z.string(),
  version: z.string(),
  environment: z.string(),
});

export type HealthResponse = z.infer<typeof healthResponseSchema>;

export class ApiError extends Error {
  constructor(
    message: string,
    readonly kind: "network" | "http" | "invalid-response",
    options?: ErrorOptions,
  ) {
    super(message, options);
    this.name = "ApiError";
  }
}

export function healthUrl(baseUrl: string): string {
  return `${baseUrl.replace(/\/+$/, "")}/api/v1/health`;
}

/** Fetch and validate GET {API}/api/v1/health. Throws ApiError on any failure. */
export async function fetchHealth(
  baseUrl: string = env.NEXT_PUBLIC_API_BASE_URL,
  signal?: AbortSignal,
): Promise<HealthResponse> {
  let response: Response;
  try {
    response = await fetch(healthUrl(baseUrl), {
      headers: { Accept: "application/json" },
      cache: "no-store",
      signal,
    });
  } catch (cause) {
    throw new ApiError(`Could not reach the API at ${baseUrl}`, "network", { cause });
  }

  if (!response.ok) {
    throw new ApiError(`API responded with HTTP ${response.status}`, "http");
  }

  let body: unknown;
  try {
    body = await response.json();
  } catch (cause) {
    throw new ApiError("API returned a non-JSON response", "invalid-response", { cause });
  }

  const parsed = healthResponseSchema.safeParse(body);
  if (!parsed.success) {
    throw new ApiError("API health response did not match the expected shape", "invalid-response", {
      cause: parsed.error,
    });
  }
  return parsed.data;
}
