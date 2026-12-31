import type { Breadcrumb, ErrorEvent } from "@sentry/nextjs";

const FILTERED = "[Filtered]";

/** Query parameters whose values must never leave the browser/server. */
const SENSITIVE_PARAMS = new Set([
  "code",
  "token",
  "access_token",
  "refresh_token",
  "id_token",
  "provider_token",
  "provider_refresh_token",
  "state",
  "apikey",
  "api_key",
  "key",
  "password",
  "secret",
  "code_verifier",
  "code_challenge",
]);

const SENSITIVE_HEADERS = new Set([
  "authorization",
  "cookie",
  "set-cookie",
  "x-api-key",
  "apikey",
  "proxy-authorization",
]);

/** Keys that may carry credentials or editor content wherever they appear in an event. */
const SENSITIVE_KEY =
  /(authorization|cookie|token|ticket|password|secret|api[-_]?key|content|document|blocks|ydoc|yjs|transcript|audio|pcm)/i;

const JWT_LIKE = /eyJ[\w-]{5,}\.[\w-]{5,}\.[\w-]*/g;
const BEARER = /Bearer\s+[\w.~+/-]+=*/gi;

export function scrubString(value: string): string {
  return value.replace(JWT_LIKE, FILTERED).replace(BEARER, `Bearer ${FILTERED}`);
}

/** Replace the values of sensitive query parameters (and drop the hash fragment's secrets). */
export function scrubUrl(raw: string): string {
  const [beforeHash = "", hash] = raw.split("#", 2);
  const queryStart = beforeHash.indexOf("?");
  let result = beforeHash;
  if (queryStart !== -1) {
    const params = new URLSearchParams(beforeHash.slice(queryStart + 1));
    for (const key of [...params.keys()]) {
      if (SENSITIVE_PARAMS.has(key.toLowerCase())) params.set(key, FILTERED);
    }
    result = `${beforeHash.slice(0, queryStart)}?${params.toString().replaceAll("%5BFiltered%5D", FILTERED)}`;
  }
  if (hash !== undefined) {
    // OAuth implicit-style fragments (#access_token=...) are removed entirely.
    return /(^|&)(access_token|refresh_token|id_token|code)=/i.test(hash)
      ? result
      : `${result}#${hash}`;
  }
  return result;
}

function scrubValue(value: unknown, depth: number): unknown {
  if (typeof value === "string") return scrubString(value);
  if (depth > 6 || value === null || typeof value !== "object") return value;
  if (Array.isArray(value)) return value.map((item) => scrubValue(item, depth + 1));
  const out: Record<string, unknown> = {};
  for (const [key, inner] of Object.entries(value)) {
    out[key] = SENSITIVE_KEY.test(key) ? FILTERED : scrubValue(inner, depth + 1);
  }
  return out;
}

function scrubHeaders(headers: Record<string, unknown>): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(headers)) {
    out[key] = SENSITIVE_HEADERS.has(key.toLowerCase()) ? FILTERED : value;
  }
  return out;
}

export function scrubEvent<T extends ErrorEvent>(event: T): T {
  const next = { ...event };
  if (next.request) {
    const request = { ...next.request };
    if (request.url) request.url = scrubUrl(request.url);
    if (typeof request.query_string === "string")
      request.query_string = scrubUrl(`?${request.query_string}`).slice(1);
    else if (request.query_string) request.query_string = FILTERED;
    if (request.headers) request.headers = scrubHeaders(request.headers) as Record<string, string>;
    delete request.cookies;
    delete request.data; // request bodies can contain page content
    next.request = request;
  }
  if (next.user) next.user = next.user.id ? { id: next.user.id } : {};
  if (next.extra) next.extra = scrubValue(next.extra, 0) as typeof next.extra;
  if (next.contexts) next.contexts = scrubValue(next.contexts, 0) as typeof next.contexts;
  if (next.exception?.values) {
    next.exception = {
      ...next.exception,
      values: next.exception.values.map((entry) => ({
        ...entry,
        value: entry.value ? scrubString(entry.value) : entry.value,
      })),
    };
  }
  if (next.message) next.message = scrubString(next.message);
  if (next.breadcrumbs) {
    next.breadcrumbs = next.breadcrumbs
      .map((crumb) => scrubBreadcrumb(crumb))
      .filter((crumb): crumb is Breadcrumb => crumb !== null);
  }
  return next;
}

/**
 * Console output and typed input may contain editor content, so those crumbs are dropped.
 * So are WebSocket crumbs: the voice socket carries microphone audio and transcripts. (The
 * default Sentry browser integrations do not record WebSocket traffic; this is a guard.)
 */
export function scrubBreadcrumb(crumb: Breadcrumb): Breadcrumb | null {
  if (crumb.category === "console" || crumb.category === "ui.input") return null;
  if (typeof crumb.category === "string" && /^(websocket|ws|voice|audio)/i.test(crumb.category)) {
    return null;
  }
  const next = { ...crumb };
  if (next.message) next.message = scrubString(next.message);
  if (next.data) {
    const data = scrubValue(next.data, 0) as Record<string, unknown>;
    for (const key of ["url", "from", "to"]) {
      if (typeof data[key] === "string") data[key] = scrubUrl(data[key]);
    }
    if (data.headers && typeof data.headers === "object") {
      data.headers = scrubHeaders(data.headers as Record<string, unknown>);
    }
    next.data = data;
  }
  return next;
}
