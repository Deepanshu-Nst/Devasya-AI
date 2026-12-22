import { Badge } from "@devasya/ui/components/badge";

import type { RunStatus } from "@/lib/api/agents-schemas";

import { STATUS_LABELS } from "./run-state";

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

export function RunStatusBadge({ status }: { status: RunStatus }) {
  return (
    <Badge variant={VARIANTS[status]} data-testid="run-status" data-run-status={status}>
      {STATUS_LABELS[status]}
    </Badge>
  );
}
