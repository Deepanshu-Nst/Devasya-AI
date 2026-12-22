"use client";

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
    <span
      data-testid="workspace-name"
      className="hidden max-w-48 truncate text-sm font-medium sm:block"
    >
      {state.workspace.name}
    </span>
  );
}
