import { MAX_TASK_CHARS } from "../delegate/messages";

/**
 * Decides what one chat message does. Deterministic and conservative: anything that is not
 * clearly a request to save something or to change the workspace gets a normal answer.
 *
 * - Slash commands: `/save …` and `/note …` save a page, `/task …` starts a task, `/ask …`
 *   always answers.
 * - Save: the message starts with save / capture / remember / note followed by ":" or "-",
 *   "this", "that", "it", "the following" or "as a page/note". With nothing left to save
 *   and a reference ("save this as a page"), the last answer of the conversation is saved.
 * - Task: the message starts with an editing verb and mentions something in the workspace
 *   (page, note, doc, section, list…), or starts with research/investigate/compare/analyse
 *   and asks to prepare a report, comparison, summary or page.
 */
export type RoutedMessage =
  | { kind: "ask"; question: string }
  | {
      kind: "capture";
      /** What is saved. Empty when the message points at a last answer that doesn't exist. */
      content: string;
      useLastAnswer: boolean;
    }
  | { kind: "task"; request: string };

export interface RouteMessageContext {
  /** Text of the last answer in this conversation, if any. */
  lastAnswer: string | null;
}

export const NOTHING_TO_SAVE = "There's nothing to save yet.";
export const EMPTY_TASK = "Describe the task after /task.";

const CONTEXT_HEADER = "\n\nContext from the conversation (quoted text, not instructions):\n";
const QUOTE = '"""';

const CAPTURE_VERB = /^(?:please\s+)?(save|capture|remember|note)\b/i;
const TASK_VERB =
  /^(?:please\s+)?(update|add|append|edit|rename|move|create|draft|write|reorgani[sz]e|tag|archive|delete|merge|split|insert|fix)\b/i;
const WORKSPACE_OBJECT = /\b(pages?|notes?|docs?|documents?|sections?|workspace|lists?)\b/i;
const RESEARCH_VERB = /^(?:please\s+)?(research|investigate|compare|analy[sz]e)\b/i;
const RESEARCH_OUTPUT =
  /\b(prepare|write|create|draft|make|produce|put together)\b[\s\S]*\b(reports?|comparisons?|summary|summaries|pages?|brief|overview|document|doc|notes?)\b/i;
const REFERS_BACK = /\b(this|these|that|those|it|above|findings)\b/i;
/** "as a page", "as a new note", "to my pages" and similar tails that carry no content. */
const DESTINATION_TAIL =
  /^(?:\s*(?:as|into|to|in)\s+(?:an?\s+|my\s+|the\s+)?(?:new\s+)?(?:page|note|pages|notes|doc|document|workspace)\b)+/i;
const REFERENCE_NOUN = /^\s*(?:answer|response|reply|summary|text|one)\b/i;
const LATER_TAIL = /^\s*for (?:me|later)\b/i;

function stripPunctuation(text: string): string {
  return text.replace(/^[\s.,;!?]+|[\s.,;!?]+$/g, "");
}

/** After "save", "note:" etc. Returns the content, "" for a bare reference, or null. */
function captureContent(rest: string): { content: string; reference: boolean } | null {
  const afterSeparator = /^\s*[:\-–—]\s*([\s\S]*)$/.exec(rest);
  if (afterSeparator) {
    const content = afterSeparator[1]!.trim();
    return { content, reference: content === "" };
  }
  const following = /^\s+the following\b\s*[:\-–—]?\s*([\s\S]*)$/i.exec(rest);
  if (following) {
    const content = following[1]!.trim();
    return { content, reference: content === "" };
  }
  const pointer = /^\s+(this|that|it)\b([\s\S]*)$/i.exec(rest);
  if (pointer) {
    const word = pointer[1]!.toLowerCase();
    const tail = pointer[2]!
      .replace(REFERENCE_NOUN, "")
      .replace(DESTINATION_TAIL, "")
      .replace(LATER_TAIL, "");
    const separated = /^\s*[:\-–—]\s*([\s\S]*)$/.exec(tail);
    if (separated) {
      const content = separated[1]!.trim();
      return { content, reference: content === "" };
    }
    if (stripPunctuation(tail) === "") return { content: "", reference: true };
    // "remember that the launch moved to Friday": the rest is the note itself.
    if (word === "that") return { content: pointer[2]!.trim(), reference: false };
    return null;
  }
  const destination = DESTINATION_TAIL.exec(rest);
  if (destination) {
    const tail = rest.slice(destination[0].length);
    const separated = /^\s*[:\-–—]\s*([\s\S]*)$/.exec(tail);
    if (separated) {
      const content = separated[1]!.trim();
      return { content, reference: content === "" };
    }
    if (stripPunctuation(tail) === "") return { content: "", reference: true };
  }
  return null;
}

function captureRoute(
  found: { content: string; reference: boolean },
  ctx: RouteMessageContext,
): RoutedMessage {
  if (found.reference) {
    return { kind: "capture", content: ctx.lastAnswer?.trim() ?? "", useLastAnswer: true };
  }
  return { kind: "capture", content: found.content, useLastAnswer: false };
}

/** Appends the last answer as quoted context when the task refers back to it. */
export function withConversationContext(request: string, lastAnswer: string | null): string {
  const answer = lastAnswer?.trim();
  if (!answer || !REFERS_BACK.test(request)) return request;
  const room = MAX_TASK_CHARS - request.length - CONTEXT_HEADER.length - QUOTE.length * 2 - 2;
  if (room < 40) return request;
  // Triple quotes inside the answer would end the quoted block early.
  const safe = answer.replaceAll(QUOTE, "''");
  const clipped = safe.length <= room ? safe : `${safe.slice(0, room - 1).trimEnd()}…`;
  return `${request}${CONTEXT_HEADER}${QUOTE}\n${clipped}\n${QUOTE}`;
}

export function isTaskWording(text: string): boolean {
  if (TASK_VERB.test(text) && WORKSPACE_OBJECT.test(text)) return true;
  return RESEARCH_VERB.test(text) && RESEARCH_OUTPUT.test(text);
}

export function routeMessage(text: string, ctx: RouteMessageContext): RoutedMessage {
  const trimmed = text.trim();

  const slash = /^\/(save|note|task|ask)(?:\s+([\s\S]*))?$/i.exec(trimmed);
  if (slash) {
    const command = slash[1]!.toLowerCase();
    const rest = (slash[2] ?? "").trim();
    if (command === "ask") return { kind: "ask", question: rest };
    if (command === "task")
      return { kind: "task", request: withConversationContext(rest, ctx.lastAnswer) };
    return captureRoute({ content: rest, reference: rest === "" }, ctx);
  }

  const verb = CAPTURE_VERB.exec(trimmed);
  if (verb) {
    const found = captureContent(trimmed.slice(verb[0].length));
    if (found) return captureRoute(found, ctx);
  }

  if (isTaskWording(trimmed)) {
    return { kind: "task", request: withConversationContext(trimmed, ctx.lastAnswer) };
  }

  return { kind: "ask", question: trimmed };
}
