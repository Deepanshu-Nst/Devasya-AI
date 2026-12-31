/**
 * Labelling rules for knowledge-graph facts. Only `confirmed` (a structural fact or a person
 * confirmed it) reads as established; everything else is shown as inferred or with its
 * own status, never as a plain fact.
 */

export type FactTone = "confirmed" | "inferred" | "rejected" | "deleted";

export const NODE_TYPE_LABELS: Record<string, string> = {
  person: "Person",
  organization: "Organization",
  project: "Project",
  document: "Document",
  page: "Page",
  task: "Task",
  decision: "Decision",
  event: "Event",
  concept: "Concept",
  topic: "Topic",
  tool: "Tool",
  custom: "Custom",
};

export function nodeTypeLabel(type: string, customType?: string | null): string {
  if (type === "custom" && customType) return customType.replaceAll("_", " ");
  return NODE_TYPE_LABELS[type] ?? type;
}

export function factTone(status: string): FactTone {
  if (status === "confirmed") return "confirmed";
  if (status === "rejected") return "rejected";
  if (status === "deleted") return "deleted";
  // Unknown statuses are treated as unverified.
  return "inferred";
}

export const FACT_LABELS: Record<FactTone, string> = {
  confirmed: "Confirmed",
  inferred: "Inferred",
  rejected: "Rejected",
  deleted: "Removed",
};

export function factLabel(status: string): string {
  return FACT_LABELS[factTone(status)];
}

/** True when the edge must be drawn dashed (anything not confirmed). */
export function isDashed(status: string): boolean {
  return factTone(status) !== "confirmed";
}

export const BASIS_LABELS: Record<string, string> = {
  structural: "Page structure or links",
  extracted: "Extracted from text",
  user: "Confirmed by a person",
};

export function basisLabel(basis: string): string {
  return BASIS_LABELS[basis] ?? basis;
}

/** Edge type `WORKS_ON` → "works on". */
export function edgeTypeLabel(type: string): string {
  return type.toLowerCase().replaceAll("_", " ");
}

/** 0..1 → "82%"; null → "–". */
export function formatPercent(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "–";
  return `${Math.round(value * 100)}%`;
}
