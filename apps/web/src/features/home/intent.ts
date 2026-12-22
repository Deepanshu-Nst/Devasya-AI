export type ComposerIntent = "ask" | "capture" | "delegate";

export const INTENT_LABELS: Record<ComposerIntent, string> = {
  ask: "Ask",
  capture: "Capture",
  delegate: "Delegate",
};

export const INTENT_DESCRIPTIONS: Record<ComposerIntent, string> = {
  ask: "Get a cited answer from your pages.",
  capture: "Save this as a new page.",
  delegate: "Hand the task to an agent. You review every change.",
};

const QUESTION_START = /^(who|what|when|where|why|how|which|is|are|does|did|can)\b/i;
const WRITE_START =
  /^(summari[sz]e\s+and\s+add|add|create|make|write|draft|update|change|rename|move|turn|plan|schedule)\b/i;

/**
 * Best guess of what the user wants from the wording alone. The user's explicit choice in the
 * composer always wins over this.
 */
export function inferIntent(text: string): ComposerIntent {
  const trimmed = text.trim();
  if (trimmed === "") return "capture";
  if (trimmed.endsWith("?") || QUESTION_START.test(trimmed)) return "ask";
  if (WRITE_START.test(trimmed)) return "delegate";
  return "capture";
}
