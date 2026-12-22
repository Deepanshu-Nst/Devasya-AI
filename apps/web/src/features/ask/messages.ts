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

export type AskFailureKind = "retrieval" | "answer" | "not_configured" | "busy" | "request";

export interface AskFailure {
  kind: AskFailureKind;
  title: string;
  detail: string;
  retryable: boolean;
}

const RETRIEVAL_CODES = new Set(["retrieval_timeout", "semantic_search_unavailable"]);
const ANSWER_CODES = new Set([
  "llm_unavailable",
  "llm_timeout",
  "llm_empty_response",
  "internal_error",
  "stream_interrupted",
  "ask_failed",
]);
const BUSY_CODES = new Set(["rate_limited", "llm_rate_limited", "rate_limit_unavailable"]);

/**
 * A failed request, explained so it can never be mistaken for an abstention ("not enough
 * information"): these are problems running Ask, not gaps in the user's pages.
 */
export function askFailure(code: string | undefined, error: unknown = null): AskFailure {
  const c = code ?? (isApiError(error) ? error.code : undefined);
  if (c === "llm_not_configured") {
    return {
      kind: "not_configured",
      title: "Ask isn't set up on this server",
      detail:
        "An administrator needs to configure a language model provider before Devasya can answer questions.",
      retryable: false,
    };
  }
  if (c && RETRIEVAL_CODES.has(c)) {
    return {
      kind: "retrieval",
      title: "Devasya couldn't search your workspace right now",
      detail:
        c === "retrieval_timeout"
          ? "Searching your pages took too long. This is a temporary problem, not missing information. Try again."
          : "Search is still starting up. This is a temporary problem, not missing information. Try again in a moment.",
      retryable: true,
    };
  }
  if (c && BUSY_CODES.has(c)) {
    return {
      kind: "busy",
      title: "Ask is busy right now",
      detail: askErrorMessage(error, c === "llm_rate_limited" ? "rate_limited" : c),
      retryable: true,
    };
  }
  if (c === "network_error" || isApiError(error, "network")) {
    return {
      kind: "retrieval",
      title: "Devasya couldn't search your workspace right now",
      detail: "Devasya can't be reached. Check your connection and try again.",
      retryable: true,
    };
  }
  if (isApiError(error) && (error.kind === "validation" || error.kind === "not-found")) {
    return {
      kind: "request",
      title: "This question couldn't be sent",
      detail: askErrorMessage(error),
      retryable: false,
    };
  }
  if (!c || ANSWER_CODES.has(c) || c.startsWith("llm_")) {
    return {
      kind: "answer",
      title: "Devasya couldn't write an answer right now",
      detail:
        "The answer service had a problem. This is not a gap in your pages. Try again in a moment.",
      retryable: true,
    };
  }
  return {
    kind: "answer",
    title: "Devasya couldn't answer right now",
    detail: "Something went wrong while answering. Try again in a moment.",
    retryable: true,
  };
}
