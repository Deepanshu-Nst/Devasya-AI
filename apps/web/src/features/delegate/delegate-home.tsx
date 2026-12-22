"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState, type ReactNode } from "react";

import { Button } from "@devasya/ui/components/button";
import { Spinner } from "@devasya/ui/components/spinner";

import { PageHeader } from "@/components/page-header";

import { useCapabilities } from "../workspace/use-capabilities";
import { useWorkspaceState } from "../workspace/workspace-provider";
import { delegateErrorMessage } from "./messages";
import { RunHistory } from "./run-history";
import { TaskComposer } from "./task-composer";
import { useCreateRun } from "./use-delegate";

/** Reads `?task=` (from the command palette) to prefill the composer. */
function WithTaskFromUrl({ children }: { children: (task: string) => ReactNode }) {
  const task = useSearchParams().get("task") ?? "";
  return <>{children(task)}</>;
}

export function DelegateHome() {
  const workspace = useWorkspaceState();
  const router = useRouter();
  const create = useCreateRun();
  const [error, setError] = useState<string | null>(null);
  const capabilities = useCapabilities();
  const delegateCapability = capabilities.data?.delegate ?? null;
  const unavailableReason =
    delegateCapability && !delegateCapability.available
      ? (delegateCapability.reason ?? "This server isn't set up to run agents.")
      : null;

  if (workspace.status === "loading") {
    return (
      <p className="text-muted-foreground flex items-center gap-2 text-sm">
        <Spinner label="Loading workspace" /> Loading…
      </p>
    );
  }
  if (workspace.status === "error") {
    return (
      <div role="alert" className="flex flex-col items-start gap-2 text-sm">
        <p className="text-destructive">Could not load your workspace.</p>
        <Button variant="outline" size="sm" onClick={workspace.retry}>
          Retry
        </Button>
      </div>
    );
  }

  const workspaceName = workspace.workspace.name;
  function renderComposer(task: string) {
    return (
      <TaskComposer
        key={task}
        initialTask={task}
        unavailableReason={unavailableReason}
        workspaceName={workspaceName}
        pending={create.isPending}
        error={error}
        onSubmit={async (input) => {
          setError(null);
          try {
            const run = await create.mutateAsync(input);
            router.push(`/delegate/runs/${run.id}`);
            return true;
          } catch (cause) {
            setError(delegateErrorMessage(cause));
            return false;
          }
        }}
      />
    );
  }

  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-4">
      <PageHeader
        title="Agents"
        description="Describe an outcome. Devasya plans it, works through your workspace and sends any changes to Review."
      />
      <Suspense fallback={renderComposer("")}>
        <WithTaskFromUrl>{(task) => renderComposer(task)}</WithTaskFromUrl>
      </Suspense>
      <section aria-label="Recent runs" className="flex flex-col gap-2">
        <h2 className="text-sm font-semibold">Recent runs</h2>
        <RunHistory />
      </section>
    </div>
  );
}
