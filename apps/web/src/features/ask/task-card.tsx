"use client";

import { AlertTriangle, CheckCircle2, ListChecks } from "lucide-react";
import type { Route } from "next";
import Link from "next/link";
import { useState } from "react";

import { Button } from "@devasya/ui/components/button";
import { Spinner } from "@devasya/ui/components/spinner";

import type { AgentRun } from "@/lib/api/agents-schemas";
import type { ChangesetDetail } from "@/lib/api/changesets-schemas";
import { isApiError } from "@/lib/api/errors";

import { DiffView } from "../changesets/diff-view";
import {
  canApprove,
  canReject,
  canUndo,
  changesetErrorMessage,
  isDestructive,
  updatedPageId,
} from "../changesets/status";
import { useChangeset, useDecideChangeset, type Decision } from "../changesets/use-changesets";
import { runOutcome } from "../delegate/run-state";
import { useRunLive } from "../delegate/use-delegate";

const FAILURE_REASONS: Record<string, string> = {
  agent_not_configured: "tasks aren't set up on this server.",
  forbidden: "you don't have permission to make that change.",
  timeout: "it took too long.",
  limit_timeout: "it took too long.",
  all_steps_failed: "none of the steps worked.",
  document_service_unavailable: "your pages couldn't be reached.",
  tool_unavailable: "something it needed isn't available here.",
};

/** Plain words for why a task stopped, without internal codes. */
export function taskFailureReason(code: string | null | undefined): string {
  if (code && FAILURE_REASONS[code]) return FAILURE_REASONS[code];
  if (code?.startsWith("llm_"))
    return "Devasya couldn't think it through right now. Try again later.";
  return "something went wrong.";
}

export type TaskPhase = "working" | "review" | "done" | "failed" | "stopped";

export function taskPhase(run: AgentRun): TaskPhase {
  switch (run.status) {
    case "queued":
    case "planning":
    case "running":
      return "working";
    case "waiting_approval":
      return "review";
    case "completed":
      return runOutcome(run).kind === "all_failed" ? "failed" : "done";
    case "failed":
      return "failed";
    case "cancelled":
      return "stopped";
  }
}

export function taskStatusText(run: AgentRun): string {
  const phase = taskPhase(run);
  if (phase === "working") return "Working on it…";
  if (phase === "review") return "Waiting for your review";
  if (phase === "stopped") return "Stopped";
  if (phase === "failed")
    return `Couldn't finish: ${taskFailureReason(run.error_code ?? "all_steps_failed")}`;
  return runOutcome(run).kind === "partial" ? "Done, but some steps didn't work" : "Done";
}

/**
 * A task started from the chat: plain status, the result, and every change it proposes with
 * Approve / Reject (and Undo after applying), using the same changeset endpoints and cache
 * updates as the review page.
 */
export function TaskCard({ runId, title }: { runId: string; title: string }) {
  const { query } = useRunLive(runId);

  let body;
  if (query.isPending) {
    body = (
      <p className="text-muted-foreground flex items-center gap-2 text-sm">
        <Spinner label="Loading task" /> Loading task…
      </p>
    );
  } else if (query.isError) {
    body = isApiError(query.error, "not-found") ? (
      <p className="text-muted-foreground text-sm">This task is no longer available.</p>
    ) : (
      <div role="alert" className="flex items-center gap-2 text-sm">
        <p className="text-destructive">Couldn&apos;t load this task.</p>
        <Button variant="outline" size="sm" onClick={() => void query.refetch()}>
          Retry
        </Button>
      </div>
    );
  } else {
    const { run, changesets } = query.data;
    const phase = taskPhase(run);
    const result = phase === "done" ? (run.summary ?? run.result.answer) : null;
    body = (
      <>
        <p
          role="status"
          data-testid="task-status"
          data-phase={phase}
          data-run-status={run.status}
          className={
            phase === "failed"
              ? "text-destructive flex items-center gap-2 text-sm"
              : "text-muted-foreground flex items-center gap-2 text-sm"
          }
        >
          {phase === "working" ? <Spinner label="Working" /> : null}
          {phase === "done" ? (
            <CheckCircle2 className="size-4 text-emerald-600" aria-hidden="true" />
          ) : null}
          {phase === "failed" ? <AlertTriangle className="size-4" aria-hidden="true" /> : null}
          {taskStatusText(run)}
        </p>
        {result ? (
          <p
            data-testid="task-result"
            className="line-clamp-6 text-sm break-words whitespace-pre-wrap"
          >
            {result}
          </p>
        ) : null}
        {changesets.length > 0 ? (
          <ul className="flex flex-col gap-3">
            {changesets.map((changeset) => (
              <li key={changeset.id}>
                <InlineChange changesetId={changeset.id} />
              </li>
            ))}
          </ul>
        ) : null}
      </>
    );
  }

  return (
    <article
      aria-label={`Task: ${title}`}
      data-testid="task-card"
      data-run-id={runId}
      className="bg-surface flex flex-col gap-3 rounded-xl border p-4 shadow-xs"
    >
      <header className="flex items-start justify-between gap-3">
        <h3 className="flex min-w-0 items-start gap-2 text-sm font-medium">
          <ListChecks className="text-muted-foreground mt-0.5 size-4 shrink-0" aria-hidden="true" />
          <span className="line-clamp-2">{title || "Task"}</span>
        </h3>
        <Link
          href={`/delegate/runs/${runId}` as Route}
          data-testid="task-details"
          className="text-muted-foreground shrink-0 text-xs underline-offset-4 hover:underline"
        >
          Details
        </Link>
      </header>
      {body}
    </article>
  );
}

function ChangeOutcome({ detail }: { detail: ChangesetDetail }) {
  switch (detail.status) {
    case "approved":
      return <>Applying…</>;
    case "rejected":
      return <>Rejected. The page was not changed.</>;
    case "reverted":
      return <>Undone. The page is back to how it was.</>;
    case "conflicted":
      return <>The page changed since this was proposed, so nothing was applied.</>;
    case "failed":
      return <>Couldn&apos;t apply this change.</>;
    case "draft":
      return <>Being prepared…</>;
    default:
      return null;
  }
}

/** One proposed change of a task, reviewed in place. */
export function InlineChange({ changesetId }: { changesetId: string }) {
  const query = useChangeset(changesetId);
  const decide = useDecideChangeset(changesetId);
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (query.isPending) {
    return (
      <p className="text-muted-foreground flex items-center gap-2 text-sm">
        <Spinner label="Loading change" /> Loading the proposed change…
      </p>
    );
  }
  if (query.isError) {
    return (
      <div role="alert" className="flex items-center gap-2 text-sm">
        <p className="text-destructive">{changesetErrorMessage(query.error)}</p>
        <Button variant="outline" size="sm" onClick={() => void query.refetch()}>
          Retry
        </Button>
      </div>
    );
  }

  const detail = query.data;
  const busy = decide.isPending;
  const pageTitle = detail.page_title || detail.preview.page_title || "a new page";
  const pageId = updatedPageId(detail);

  function run(decision: Decision) {
    setError(null);
    decide.mutate(decision, {
      onError: (cause) => setError(changesetErrorMessage(cause)),
      onSettled: () => setConfirming(false),
    });
  }

  return (
    <section
      aria-label={`Proposed change: ${detail.summary || pageTitle}`}
      data-testid="task-change"
      data-changeset-status={detail.status}
      className="flex flex-col gap-2 rounded-lg border p-3"
    >
      <p className="text-sm">
        <span className="font-medium">{detail.summary || "Proposed change"}</span>
        <span className="text-muted-foreground"> · {pageTitle}</span>
      </p>

      {detail.status === "awaiting_approval" || detail.status === "failed" ? (
        <DiffView preview={detail.preview} />
      ) : null}

      <div className="flex flex-wrap items-center gap-2 text-sm">
        {detail.status === "applied" ? (
          <span data-testid="task-applied" className="flex items-center gap-1.5">
            <CheckCircle2 className="size-4 text-emerald-600" aria-hidden="true" /> Applied
          </span>
        ) : (
          <span className="text-muted-foreground" data-testid="task-change-outcome">
            <ChangeOutcome detail={detail} />
          </span>
        )}

        {confirming ? (
          <>
            <span className="text-muted-foreground">This removes content from the page.</span>
            <Button
              size="sm"
              disabled={busy}
              onClick={() => run("approve")}
              data-testid="task-approve-confirm"
            >
              {busy ? "Applying…" : "Apply anyway"}
            </Button>
            <Button size="sm" variant="ghost" disabled={busy} onClick={() => setConfirming(false)}>
              Cancel
            </Button>
          </>
        ) : (
          <>
            {canApprove(detail) ? (
              <Button
                size="sm"
                disabled={busy}
                data-testid="task-approve"
                onClick={() => (isDestructive(detail) ? setConfirming(true) : run("approve"))}
              >
                {busy && decide.variables === "approve"
                  ? "Applying…"
                  : detail.status === "failed"
                    ? "Try again"
                    : "Approve"}
              </Button>
            ) : null}
            {canReject(detail) ? (
              <Button
                size="sm"
                variant="outline"
                disabled={busy}
                data-testid="task-reject"
                onClick={() => run("reject")}
              >
                Reject
              </Button>
            ) : null}
            {canUndo(detail) ? (
              <Button
                size="sm"
                variant="outline"
                disabled={busy}
                data-testid="task-undo"
                onClick={() => run("undo")}
              >
                {busy && decide.variables === "undo" ? "Undoing…" : "Undo"}
              </Button>
            ) : null}
          </>
        )}

        {pageId ? (
          <Link
            href={`/pages/${pageId}` as Route}
            data-testid="task-open-page"
            className="text-accent font-medium underline-offset-4 hover:underline"
          >
            Open page
          </Link>
        ) : null}
      </div>

      {error ? (
        <p role="alert" data-testid="task-change-error" className="text-destructive text-sm">
          {error}
        </p>
      ) : null}
    </section>
  );
}
