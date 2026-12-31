import type { Workflow } from "@/lib/api/agents-schemas";

/** Workflows offered in the task composer (m6-m8-integration-contract.md section 2). */
export interface WorkflowOption {
  value: Workflow;
  label: string;
  description: string;
  /** Maintenance processes the new content of one page. */
  needsPage: boolean;
}

export const WORKFLOW_OPTIONS: readonly WorkflowOption[] = [
  {
    value: "delegate",
    label: "Delegate",
    description: "One agent plans, reads your workspace and proposes changes.",
    needsPage: false,
  },
  {
    value: "research",
    label: "Research",
    description: "Agents gather evidence, relate it to your pages and verify the cited answer.",
    needsPage: false,
  },
  {
    value: "plan_execute",
    label: "Plan & execute",
    description: "Turns an objective into a bounded plan, carries it out and verifies the result.",
    needsPage: false,
  },
  {
    value: "maintenance",
    label: "Maintenance",
    description: "Processes a page's new content: duplicates, conflicts and Living Page updates.",
    needsPage: true,
  },
  {
    value: "complex",
    label: "Complex",
    description: "The supervisor decides which agents to use for a multi-part task.",
    needsPage: false,
  },
];

export const WORKFLOW_LABELS: Record<Workflow, string> = Object.fromEntries(
  WORKFLOW_OPTIONS.map((option) => [option.value, option.label]),
) as Record<Workflow, string>;

export function workflowOption(value: Workflow): WorkflowOption {
  return WORKFLOW_OPTIONS.find((option) => option.value === value) ?? WORKFLOW_OPTIONS[0]!;
}

/** True for the supervisor workflows (everything except the M4 single agent). */
export function isMultiAgent(workflow: Workflow): boolean {
  return workflow !== "delegate";
}
