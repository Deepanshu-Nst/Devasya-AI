import { Badge } from "@devasya/ui/components/badge";

import type { RunStatus } from "@/lib/api/agents-schemas";

import { STATUS_LABELS, type RunOutcomeView } from "./run-state";

const VARIANTS: Record<
  RunStatus,
  "default" | "secondary" | "outline" | "accent" | "success" | "destructive"
> = {
  queued: "outline",
  planning: "secondary",
  running: "secondary",
  waiting_approval: "accent",
  completed: "success",
  failed: "destructive",
  cancelled: "outline",
};

/**
 * Run status, corrected by the run's outcome: a completed run where some steps failed is
 * "Completed with issues", and one where nothing succeeded is "Failed". `data-run-status`
 * stays the server status.
 */
export function RunStatusBadge({
  status,
  outcome = "none",
}: {
  status: RunStatus;
  outcome?: RunOutcomeView["kind"];
}) {
  let label = STATUS_LABELS[status];
  let variant = VARIANTS[status];
  let className: string | undefined;
  if (status === "completed" && outcome === "partial") {
    label = "Completed with issues";
    variant = "outline";
    className = "border-amber-500/50 text-amber-700 dark:text-amber-400";
  } else if (status === "completed" && outcome === "all_failed") {
    label = "Failed";
    variant = "destructive";
  }
  return (
    <Badge
      variant={variant}
      className={className}
      data-testid="run-status"
      data-run-status={status}
      data-run-outcome={outcome}
    >
      {label}
    </Badge>
  );
}
