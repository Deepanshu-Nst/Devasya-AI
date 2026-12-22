"use client";

import { ListChecks } from "lucide-react";
import type { Route } from "next";
import Link from "next/link";

import { Button } from "@devasya/ui/components/button";
import { EmptyState } from "@devasya/ui/components/empty-state";

import type { AgentRun } from "@/lib/api/agents-schemas";

import { delegateErrorMessage } from "./messages";
import { runOutcome } from "./run-state";
import { RunStatusBadge } from "./run-status-badge";
import { useRunHistory } from "./use-delegate";

function formatTime(iso: string): string {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleString();
}

function RunRow({ run }: { run: AgentRun }) {
  return (
    <li>
      <Link
        href={`/delegate/runs/${run.id}` as Route}
        data-testid="run-history-item"
        className="hover:bg-muted focus-visible:ring-ring flex flex-col gap-1 rounded-md border p-3 outline-none focus-visible:ring-2"
      >
        <span className="line-clamp-2 text-sm font-medium">{run.request}</span>
        <span className="text-muted-foreground flex flex-wrap items-center gap-2 text-xs">
          <RunStatusBadge status={run.status} outcome={runOutcome(run).kind} />
          <time dateTime={run.created_at}>{formatTime(run.created_at)}</time>
          {run.result.changeset_ids.length > 0 ? (
            <span>
              {run.result.changeset_ids.length}{" "}
              {run.result.changeset_ids.length === 1 ? "proposed change" : "proposed changes"}
            </span>
          ) : null}
        </span>
      </Link>
    </li>
  );
}

export function RunHistory() {
  const history = useRunHistory();
  if (history.isPending) {
    return (
      <div aria-busy="true" aria-label="Loading tasks" className="flex flex-col gap-2">
        {[0, 1, 2].map((i) => (
          <div key={i} className="bg-muted h-16 animate-pulse rounded-md" />
        ))}
      </div>
    );
  }
  if (history.isError) {
    return (
      <div role="alert" className="flex flex-col items-start gap-2 text-sm">
        <p className="text-destructive">{delegateErrorMessage(history.error)}</p>
        <Button variant="outline" size="sm" onClick={() => void history.refetch()}>
          Retry
        </Button>
      </div>
    );
  }
  const runs = history.data.pages.flatMap((page) => page.items);
  if (runs.length === 0) {
    return (
      <EmptyState
        icon={ListChecks}
        title="No tasks yet"
        description="Ask Devasya to do something. Any changes it proposes wait for your review."
        className="max-w-none"
      />
    );
  }
  return (
    <div className="flex flex-col gap-2">
      <ul aria-label="Tasks" className="flex flex-col gap-2">
        {runs.map((run) => (
          <RunRow key={run.id} run={run} />
        ))}
      </ul>
      {history.hasNextPage ? (
        <Button
          variant="outline"
          size="sm"
          className="w-fit"
          disabled={history.isFetchingNextPage}
          onClick={() => void history.fetchNextPage()}
        >
          {history.isFetchingNextPage ? "Loading…" : "Load more"}
        </Button>
      ) : null}
    </div>
  );
}
