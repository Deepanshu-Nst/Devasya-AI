import { createHash, randomUUID } from "node:crypto";
import { SignJWT } from "jose";
import type { Harness } from "../support/harness.js";

export const SECRET = `test-internal-secret-${"x".repeat(32)}`;

export interface CallOptions {
  secret?: string;
  sub: string;
  ws: string;
  page: string;
  /** Signed op claim; default: the route. */
  op?: "snapshot" | "apply";
  jti?: string;
  issuer?: string;
  audience?: string;
  /** Seconds relative to now. */
  iat?: number;
  lifetime?: number;
  /** Replaces the body hash claim. */
  bodyHash?: string;
  /** Replaces the JSON body (string sent as-is). */
  rawBody?: string;
  contentType?: string | null;
  authorization?: string | null;
  /** Fields merged into the JSON body. */
  body?: Record<string, unknown>;
}

export interface CallResult {
  status: number;
  json: Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any
  jti: string;
  rawBody: string;
  token: string;
}

export const baseUrl = (h: Harness): string => `http://127.0.0.1:${String(h.server.address.port)}`;

export async function sign(
  route: "snapshot" | "apply",
  rawBody: string,
  o: CallOptions,
  jti: string,
): Promise<string> {
  const now = Math.floor(Date.now() / 1000) + (o.iat ?? 0);
  return new SignJWT({
    ws: o.ws,
    page: o.page,
    op: o.op ?? route,
    body: o.bodyHash ?? createHash("sha256").update(rawBody).digest("hex"),
  })
    .setProtectedHeader({ alg: "HS256" })
    .setSubject(o.sub)
    .setIssuer(o.issuer ?? "devasya-api")
    .setAudience(o.audience ?? "devasya-collab-internal")
    .setIssuedAt(now)
    .setExpirationTime(now + (o.lifetime ?? 30))
    .setJti(jti)
    .sign(new TextEncoder().encode(o.secret ?? SECRET));
}

export async function call(
  h: Harness,
  route: "snapshot" | "apply",
  o: CallOptions,
): Promise<CallResult> {
  const rawBody =
    o.rawBody ?? JSON.stringify({ workspace_id: o.ws, page_id: o.page, user_id: o.sub, ...o.body });
  const jti = o.jti ?? randomUUID();
  const token = await sign(route, rawBody, o, jti);
  const headers: Record<string, string> = {};
  if (o.contentType !== null) headers["Content-Type"] = o.contentType ?? "application/json";
  if (o.authorization !== null) headers["Authorization"] = o.authorization ?? `Bearer ${token}`;
  const response = await fetch(`${baseUrl(h)}/internal/v1/documents/${route}`, {
    method: "POST",
    headers,
    body: rawBody,
  });
  const text = await response.text();
  let json: Record<string, any> = {}; // eslint-disable-line @typescript-eslint/no-explicit-any
  try {
    json = JSON.parse(text) as Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any
  } catch {
    json = { raw: text };
  }
  return { status: response.status, json, jti, rawBody, token };
}
