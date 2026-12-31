import type { Citation } from "@/lib/api/ask-schemas";

/**
 * Where a citation opens. The API supplies `route`; only in-app page routes are accepted.
 * `conversation` lets the page offer "Back to conversation".
 */
export function citationHref(citation: Citation, conversationId: string | null): string | null {
  if (!citation.available) return null;
  const route = citation.route;
  if (!route.startsWith("/pages/") || route.startsWith("//") || route.includes("\\")) return null;
  if (!conversationId) return route;
  const separator = route.includes("?") ? "&" : "?";
  return `${route}${separator}conversation=${encodeURIComponent(conversationId)}`;
}

export function citationMap(citations: readonly Citation[]): ReadonlyMap<string, Citation> {
  return new Map(citations.map((c) => [c.ref, c]));
}
