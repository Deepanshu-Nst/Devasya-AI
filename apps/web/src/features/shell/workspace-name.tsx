"use client";

import { Badge } from "@devasya/ui/components/badge";

import { useWorkspaceState } from "../workspace/workspace-provider";

/** Name of the selected workspace, shown in the top bar. Nothing is shown until it is known. */
export function WorkspaceName() {
  const state = useWorkspaceState();
  if (state.status === "loading") {
    return (
      <span className="text-muted-foreground hidden text-sm sm:block">Loading workspace…</span>
    );
  }
  if (state.status === "error") {
    return (
      <button
        type="button"
        onClick={state.retry}
        className="text-destructive hidden text-sm underline-offset-4 hover:underline sm:block"
      >
        Workspace unavailable. Retry
      </button>
    );
  }
  return (
    <span className="hidden items-center gap-2 sm:flex">
      <span
        data-testid="workspace-name"
        className="text-muted-foreground mr-1 max-w-48 truncate text-sm font-medium"
      >
        {state.workspace.name}
      </span>
      {state.workspace.is_sample ? (
        <Badge variant="accent" data-testid="workspace-sample-badge">
          Sample
        </Badge>
      ) : null}
    </span>
  );
}
