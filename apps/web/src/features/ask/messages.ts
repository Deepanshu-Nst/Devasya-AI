import { isApiError } from "@/lib/api/errors";

/** Friendly copy for Ask failures. Never includes server detail. */
export function askErrorMessage(error: unknown, code?: string | undefined): string {
  const c = code ?? (isApiError(error) ? error.code : undefined);
  switch (c) {
    case "rate_limited":
      return "You are asking too quickly. Wait a moment and try again.";
    case "rate_limit_unavailable":
      return "Ask is temporarily unavailable. Try again shortly.";
    case "llm_not_configured":
      return "Ask is not configured on this server yet.";
    case "retrieval_timeout":
      return "Searching your workspace took too long. Try again.";
    case "semantic_search_unavailable":
      return "Search is warming up. Try again shortly.";
    default:
      break;
  }
  if (isApiError(error)) {
    if (error.kind === "network")
      return "Can't reach Devasya. Check your connection and try again.";
    if (error.kind === "not-found") return "That conversation no longer exists.";
    if (error.kind === "validation") return "That question can't be sent. Check its length.";
  }
  return "The answer could not be generated. Please try again.";
}
