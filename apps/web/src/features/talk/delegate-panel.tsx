"use client";

import type { Route } from "next";
import Link from "next/link";
import { Check, ShieldCheck, X } from "lucide-react";

import { Button } from "@devasya/ui/components/button";
import { Spinner } from "@devasya/ui/components/spinner";

import { describeEvent, STATUS_LABELS } from "../delegate/run-state";
import { runStatusSchema } from "@/lib/api/agents-schemas";
import type { DecidedChangeset, PendingChangeset, RunView } from "./state";

function statusLabel(status: string): string {
  const parsed = runStatusSchema.safeParse(status);
  return parsed.success ? STATUS_LABELS[parsed.data] : status;
}

export function RunProgress({ run }: { run: RunView }) {
  const lines = run.events
    .map((event) => describeEvent(event))
    .filter((line): line is NonNullable<typeof line> => line !== null);
  return (
    <section
      aria-label="Delegate run"
      data-testid="voice-run"
      data-run-status={run.status}
      className="bg-surface-muted flex flex-col gap-2 rounded-lg border p-3"
    >
      <p className="flex items-center gap-2 text-sm font-medium">
        {["completed", "failed", "cancelled", "waiting_approval"].includes(run.status) ? null : (
          <Spinner label="Working" />
        )}
        Delegated task: {statusLabel(run.status)}
        <Link
          href={`/delegate/runs/${run.runId}` as Route}
          className="text-accent ml-auto text-xs font-normal underline-offset-2 hover:underline"
        >
          Open run
        </Link>
      </p>
      <ol
        className="text-muted-foreground flex flex-col gap-0.5 text-xs"
        data-testid="voice-run-events"
      >
        {lines.map((line) => (
          <li key={line.seq}>{line.text}</li>
        ))}
      </ol>
    </section>
  );
}

export function ChangesetCard({
  pending,
  onApprove,
  onReject,
}: {
  pending: PendingChangeset;
  onApprove: () => void;
  onReject: () => void;
}) {
  return (
    <section
      aria-label="Proposed change"
      data-testid="voice-changeset"
      className="flex flex-col gap-3 rounded-lg border border-amber-500/60 bg-amber-500/10 p-4"
    >
      <h3 className="flex items-center gap-2 text-sm font-semibold">
        <ShieldCheck className="size-4" aria-hidden="true" /> Proposed change, waiting for your
        approval
      </h3>
      <p data-testid="changeset-summary" className="text-sm break-words whitespace-pre-wrap">
        {pending.summary}
      </p>
      <p className="text-muted-foreground text-xs" data-testid="changeset-voice-hint">
        Nothing is applied until you approve. You can also say &ldquo;approve&rdquo; or
        &ldquo;reject&rdquo;.
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <Button
          size="sm"
          onClick={onApprove}
          disabled={pending.busy}
          data-testid="changeset-approve"
        >
          <Check aria-hidden="true" /> Approve
        </Button>
        <Button
          size="sm"
          variant="outline"
          onClick={onReject}
          disabled={pending.busy}
          data-testid="changeset-reject"
        >
          <X aria-hidden="true" /> Reject
        </Button>
        <Link
          href={`/delegate/changesets/${pending.changesetId}` as Route}
          className="text-accent text-xs underline-offset-2 hover:underline"
        >
          Review the full diff
        </Link>
      </div>
    </section>
  );
}

const DECIDED_TEXT: Record<string, string> = {
  applied: "Applied",
  rejected: "Rejected",
  conflicted: "Not applied: the page changed in the meantime",
  failed: "Could not be applied",
};

export function DecidedChangeset({ decided }: { decided: DecidedChangeset }) {
  return (
    <p
      data-testid="voice-changeset-decided"
      data-status={decided.status}
      className="bg-surface-muted flex items-center gap-2 rounded-md border px-3 py-2 text-sm"
    >
      Change {DECIDED_TEXT[decided.status] ?? decided.status}.
      <Link
        href={`/delegate/changesets/${decided.changesetId}` as Route}
        className="text-accent ml-auto text-xs underline-offset-2 hover:underline"
      >
        Details
      </Link>
    </p>
  );
}
