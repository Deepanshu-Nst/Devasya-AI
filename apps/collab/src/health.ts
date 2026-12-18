import type { IncomingMessage, ServerResponse } from "node:http";

export const SERVICE_NAME = "devasya-collab";

export function handleHttpRequest(
  request: IncomingMessage,
  response: ServerResponse,
  version: string,
): void {
  const path = (request.url ?? "").split("?")[0];
  if (request.method === "GET" && path === "/health") {
    const body = JSON.stringify({ status: "ok", service: SERVICE_NAME, version });
    response.writeHead(200, { "Content-Type": "application/json" });
    response.end(body);
    return;
  }
  response.writeHead(404, { "Content-Type": "application/json" });
  response.end(JSON.stringify({ error: "not_found" }));
}
