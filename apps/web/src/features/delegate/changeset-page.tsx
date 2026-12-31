"use client";

import { ArrowLeft } from "lucide-react";
import Link from "next/link";

import { Spinner } from "@devasya/ui/components/spinner";

import { ChangesetReview } from "../changesets/changeset-review";
import { useChangeset } from "../changesets/use-changesets";

/** The review panel on its own route. Links back to the task that proposed it, when there is one. */
export function ChangesetPage({ changesetId }: { changesetId: string }) {
  const query = useChangeset(changesetId);
  const runId = query.data?.agent_run_id ?? null;
  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-4">
      <Link
        href={runId ? `/delegate/runs/${runId}` : "/review"}
        className="text-muted-foreground hover:text-foreground flex w-fit items-center gap-1 text-sm"
      >
        <ArrowLeft className="size-4" aria-hidden="true" />{" "}
        {runId ? "Back to the task" : "All changes"}
      </Link>
      <h1 className="text-xl font-semibold tracking-tight">Review change</h1>
      {query.isPending ? (
        <p className="text-muted-foreground flex items-center gap-2 text-sm">
          <Spinner label="Loading change" /> Loading…
        </p>
      ) : null}
      <ChangesetReview changesetId={changesetId} headingLevel={2} />
    </div>
  );
}
