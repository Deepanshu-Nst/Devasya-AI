"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { FlaskConical } from "lucide-react";
import { useState } from "react";

import { Button } from "@devasya/ui/components/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@devasya/ui/components/dialog";

import { isApiError } from "@/lib/api/errors";
import type { Bootstrap, WorkspaceSummary } from "@/lib/api/schemas";
import { createSampleWorkspace, deleteWorkspace } from "@/lib/api/workspaces";
import { queryKeys } from "@/lib/query-keys";

import { useSessionUser } from "../auth/session-provider";
import { useWorkspaceState } from "./workspace-provider";

/** The workspace to return to from the sample: personal first, then any other real one. */
export function primaryWorkspace(
  workspaces: readonly WorkspaceSummary[],
  excludeId?: string,
): WorkspaceSummary | null {
  const real = workspaces.filter((w) => !w.is_sample && w.id !== excludeId);
  return real.find((w) => w.is_personal) ?? real[0] ?? null;
}

export function sampleErrorMessage(error: unknown): string {
  if (isApiError(error)) {
    if (error.code === "capture_unavailable" && error.message) return error.message;
    if (error.code === "not_sample_workspace") return "Only the sample workspace can be removed.";
    if (error.kind === "network")
      return "Can't reach Devasya. Check your connection and try again.";
  }
  return "Something went wrong with the sample workspace. Please try again.";
}

/** POST /me/sample-workspace, then switch to it. */
export function useOpenSampleWorkspace() {
  const user = useSessionUser();
  const state = useWorkspaceState();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => createSampleWorkspace(),
    onSuccess: async (sample) => {
      const key = queryKeys.bootstrap(user.id);
      // Add it to the cached list first so the selection resolves immediately.
      queryClient.setQueryData<Bootstrap>(key, (old) =>
        old && !old.workspaces.some((w) => w.id === sample.id)
          ? { ...old, workspaces: [...old.workspaces, sample] }
          : old,
      );
      if (state.status === "ready") state.selectWorkspace(sample.id);
      await queryClient.invalidateQueries({ queryKey: key });
    },
  });
}

/** DELETE /workspaces/{sample}, then switch back to the user's own workspace. */
export function useRemoveSampleWorkspace() {
  const user = useSessionUser();
  const state = useWorkspaceState();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (workspaceId: string) => deleteWorkspace(workspaceId),
    onSuccess: async (_result, workspaceId) => {
      const key = queryKeys.bootstrap(user.id);
      if (state.status === "ready") {
        const back = primaryWorkspace(state.workspaces, workspaceId);
        if (back) state.selectWorkspace(back.id);
      }
      queryClient.setQueryData<Bootstrap>(key, (old) =>
        old ? { ...old, workspaces: old.workspaces.filter((w) => w.id !== workspaceId) } : old,
      );
      queryClient.removeQueries({ queryKey: queryKeys.workspace(user.id, workspaceId) });
      await queryClient.invalidateQueries({ queryKey: key });
    },
  });
}

/** Shown on every screen while the sample workspace is selected. */
export function SampleWorkspaceBanner() {
  const state = useWorkspaceState();
  if (state.status !== "ready" || !state.workspace.is_sample) return null;
  return (
    <Banner
      workspace={state.workspace}
      workspaces={state.workspaces}
      select={state.selectWorkspace}
    />
  );
}

function Banner({
  workspace,
  workspaces,
  select,
}: {
  workspace: WorkspaceSummary;
  workspaces: WorkspaceSummary[];
  select: (id: string) => void;
}) {
  const [confirming, setConfirming] = useState(false);
  const remove = useRemoveSampleWorkspace();
  const back = primaryWorkspace(workspaces, workspace.id);
  const canRemove = workspace.role === "owner";

  return (
    <div
      role="region"
      aria-label="Sample workspace"
      data-testid="sample-banner"
      className="bg-accent-subtle text-foreground flex flex-wrap items-center gap-x-3 gap-y-2 border-b px-4 py-2 text-sm"
    >
      <FlaskConical className="text-accent size-4 shrink-0" aria-hidden="true" />
      <span className="font-medium">You&apos;re in the sample workspace — demo content</span>
      <div className="ml-auto flex flex-wrap items-center gap-2">
        {back ? (
          <Button size="sm" variant="outline" onClick={() => select(back.id)}>
            Back to my workspace
          </Button>
        ) : null}
        {canRemove ? (
          <Button size="sm" variant="ghost" onClick={() => setConfirming(true)}>
            Remove sample workspace
          </Button>
        ) : null}
      </div>
      <Dialog
        open={confirming}
        onOpenChange={(open) => {
          if (!open && !remove.isPending) setConfirming(false);
        }}
      >
        <DialogContent showCloseButton={false}>
          <DialogHeader>
            <DialogTitle>Remove the sample workspace?</DialogTitle>
            <DialogDescription>
              The sample workspace and its demo pages will be deleted. Your own workspaces are not
              affected.
            </DialogDescription>
          </DialogHeader>
          {remove.isError ? (
            <p role="alert" className="text-destructive text-sm">
              {sampleErrorMessage(remove.error)}
            </p>
          ) : null}
          <div className="flex justify-end gap-2">
            <Button
              variant="outline"
              onClick={() => setConfirming(false)}
              disabled={remove.isPending}
            >
              Cancel
            </Button>
            <Button
              disabled={remove.isPending}
              onClick={() => remove.mutate(workspace.id, { onSuccess: () => setConfirming(false) })}
            >
              {remove.isPending ? "Removing…" : "Remove"}
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
