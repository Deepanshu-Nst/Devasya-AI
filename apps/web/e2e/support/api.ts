import type { Page } from "@playwright/test";

/** The API base the e2e web build talks to (see playwright.config.ts). */
export const API_BASE = "http://127.0.0.1:8000/api/v1";

const WORKSPACE_PATH = /\/api\/v1\/workspaces\/([0-9a-f-]{36})\//i;

/**
 * The signed-in user's bearer token and current workspace id, taken from an API request the
 * app itself makes after opening `path` (test-only; used for checks the UI no longer offers).
 */
export async function apiSession(
  page: Page,
  path = "/pages",
): Promise<{ token: string; workspaceId: string }> {
  const request = page.waitForRequest(
    (r) => WORKSPACE_PATH.test(r.url()) && Boolean(r.headers()["authorization"]),
  );
  await page.goto(path);
  const seen = await request;
  const token = (seen.headers()["authorization"] ?? "").replace(/^Bearer\s+/i, "");
  const workspaceId = WORKSPACE_PATH.exec(seen.url())?.[1] ?? "";
  if (!token || !workspaceId) throw new Error("no authenticated workspace request observed");
  return { token, workspaceId };
}

/** A JSON request to the API as the signed-in user. */
export async function apiJson(
  token: string,
  method: "GET" | "POST" | "DELETE",
  path: string,
  body?: unknown,
): Promise<{ status: number; json: unknown }> {
  const response = await fetch(`${API_BASE}${path}`, {
    method,
    headers: {
      Authorization: `Bearer ${token}`,
      Accept: "application/json",
      ...(body === undefined ? {} : { "Content-Type": "application/json" }),
    },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  });
  const text = await response.text();
  let json: unknown = null;
  try {
    json = text ? JSON.parse(text) : null;
  } catch {
    json = text;
  }
  return { status: response.status, json };
}
