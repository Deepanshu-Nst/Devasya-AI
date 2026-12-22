/**
 * CSRF guard for cookie-authenticated, state-changing handlers. Accepts a request
 * only when the browser says it is same-origin: `Sec-Fetch-Site` is `same-origin`,
 * or the `Origin` header matches one of the allowed origins. A request with neither
 * header is rejected (browsers always send at least one on form POSTs).
 */
export function isSameOriginRequest(headers: Headers, allowedOrigins: readonly string[]): boolean {
  const origin = headers.get("origin");
  if (origin) return allowedOrigins.includes(origin);
  return headers.get("sec-fetch-site") === "same-origin";
}
