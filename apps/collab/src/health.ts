import type { IncomingMessage, ServerResponse } from "node:http";

export const SERVICE_NAME = "devasya-collab";

/** Resolves true when dependencies (the database pool) answer. Must not throw secrets. */
export type ReadinessCheck = () => Promise<boolean>;

/** Extra, non-secret fields for `/ready` (listener state, session counts). */
export type ReadinessDetails = () => Record<string, unknown>;

function json(response: ServerResponse, status: number, body: unknown): void {
  response.writeHead(status, { "Content-Type": "application/json" });
  response.end(JSON.stringify(body));
}

export async function handleHttpRequest(
  request: IncomingMessage,
  response: ServerResponse,
  version: string,
  readiness: ReadinessCheck | null = null,
  details: ReadinessDetails | null = null,
): Promise<void> {
  const path = (request.url ?? "").split("?")[0];
  if (request.method === "GET" && path === "/health") {
    json(response, 200, { status: "ok", service: SERVICE_NAME, version });
    return;
  }
  if (request.method === "GET" && path === "/ready" && readiness !== null) {
    let ready = false;
    try {
      ready = await readiness();
    } catch {
      ready = false;
    }
    let extra: Record<string, unknown> = {};
    try {
      extra = details?.() ?? {};
    } catch {
      extra = {};
    }
    json(response, ready ? 200 : 503, { status: ready ? "ready" : "unavailable", ...extra });
    return;
  }
  json(response, 404, { error: "not_found" });
}
