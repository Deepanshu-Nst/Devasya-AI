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
    <span className="bg-surface-muted/70 border-border/70 mr-1 hidden h-8 items-center gap-2 rounded-lg border py-1 pr-2.5 pl-1 sm:flex">
      {/* The workspace's initial on a tile in the accent tint (a look, not a switcher). */}
      <span
        aria-hidden="true"
        className="bg-accent-subtle text-accent text-2xs flex size-6 shrink-0 items-center justify-center rounded-md font-semibold uppercase"
      >
        {state.workspace.name.trim().charAt(0) || "W"}
      </span>
      <span
        data-testid="workspace-name"
        className="text-foreground/85 max-w-48 truncate text-sm font-medium"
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
