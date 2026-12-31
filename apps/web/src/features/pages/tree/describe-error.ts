import { isApiError } from "@/lib/api/errors";

/** Plain-words message for a failed page mutation (tree and page menu). */
export function describePageError(error: unknown, fallback: string): string {
  if (isApiError(error, "forbidden")) return "You do not have permission to change pages.";
  if (isApiError(error, "conflict")) return "That change conflicts with the page hierarchy.";
  if (isApiError(error, "not-found")) return "That page no longer exists.";
  return fallback;
}
