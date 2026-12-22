import type { Workflow } from "@/lib/api/agents-schemas";

/**
 * Chooses one of the existing agent workflows from the wording of a task (M9).
 *
 * Users describe an outcome; they should not have to know the internal workflow names. The
 * rules are deterministic and deliberately conservative so the choice is predictable and can
 * be explained in one sentence:
 *
 * - `maintenance` only when the user explicitly asks to keep a specific page up to date
 *   (the page action passes `pageId` and `intent: "maintain"`); it is never guessed.
 * - `research` for questions/investigations that ask for findings and no workspace edits.
 * - `complex` for tasks with two or more distinct parts (a list, or "and then").
 * - `delegate` (the single agent) for everything else, including all single edits.
 */
export interface RouteContext {
  pageId?: string | null;
  intent?: "maintain";
}

export interface RouteDecision {
  workflow: Workflow;
  /** One short sentence shown to the user ("Devasya will …"). */
  explanation: string;
}

const WRITE_VERBS =
  /\b(add|append|create|make|write|draft|update|change|edit|rename|move|archive|insert|turn|convert|fix|reorgani[sz]e|tag|file|merge|split|delete|remove|schedule|plan)\b/i;
const RESEARCH_CUES =
  /^(research|investigate|find out|look into|what do (we|i) know|what does .* say|summari[sz]e what|compare|explain|why did|who is|who are|what are|what is)\b|\b(research|investigate|find out|look into)\b/i;

function partCount(text: string): number {
  const listItems = text
    .split(/\n/)
    .filter((line) => /^\s*(?:[-*•]|\d+[.)])\s+\S/.test(line)).length;
  if (listItems >= 2) return listItems;
  const thenParts = text
    .split(/\b(?:and then|then|after that|afterwards)\b/i)
    .filter((p) => p.trim());
  if (thenParts.length >= 2) return thenParts.length;
  const clauses = text.split(/;\s*/).filter((p) => WRITE_VERBS.test(p));
  return clauses.length;
}

export function routeTask(text: string, context: RouteContext = {}): RouteDecision {
  const task = text.trim();
  if (context.intent === "maintain" && context.pageId) {
    return {
      workflow: "maintenance",
      explanation:
        "Devasya will review this page's new content and propose updates for you to approve.",
    };
  }
  if (partCount(task) >= 2) {
    return {
      workflow: "complex",
      explanation:
        "This task has several parts. Devasya will split it up, work through each part and propose any changes for review.",
    };
  }
  if (RESEARCH_CUES.test(task) && !WRITE_VERBS.test(task.replace(RESEARCH_CUES, ""))) {
    return {
      workflow: "research",
      explanation:
        "Devasya will search your workspace, gather evidence and write a cited report. It will not change your pages.",
    };
  }
  return {
    workflow: "delegate",
    explanation:
      "Devasya will plan the task, read the pages it needs and propose changes for you to review.",
  };
}
