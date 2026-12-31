"use client";

import { AlertTriangle, ArrowUpRight, ListChecks } from "lucide-react";
import type { Route } from "next";
import Link from "next/link";
import { useState } from "react";

import { Button } from "@devasya/ui/components/button";
import { Spinner } from "@devasya/ui/components/spinner";
import { SuccessCheck } from "@devasya/ui/components/success-check";
import { cn } from "@devasya/ui/lib/utils";

import type { AgentRun } from "@/lib/api/agents-schemas";
import type { ChangesetDetail, ChangesetSummary } from "@/lib/api/changesets-schemas";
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
import {
  useChangeset,
  useDecideChangeset,
  useRefreshChangesetsOn,
  type Decision,
} from "../changesets/use-changesets";
import { runOutcome } from "../delegate/run-state";
import { canEditRole, useWorkspaceScope } from "../workspace/use-workspace";
import { useRunLive } from "../delegate/use-delegate";
import { VIEWER_TASK_NOTE } from "./use-chat-actions";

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

/** Internal directives such as `[[agent:append <id> | text]]` are never shown to people. */
const DIRECTIVE = /\[\[[\s\S]*?\]\]/g;
export const TASK_TITLE_MAX = 72;

/** The user's request without directive syntax, on one line. */
export function cleanTaskRequest(title: string): string {
  return title.replace(DIRECTIVE, " ").replace(/\s+/g, " ").trim();
}

/**
 * A one-line version of the request for the card header: cut at a word boundary with an
 * ellipsis. The user's own message sits right above the card, so the full text isn't repeated.
 */
export function shortTaskTitle(title: string, max = TASK_TITLE_MAX): string {
  const clean = cleanTaskRequest(title);
  if (clean.length <= max) return clean;
  const cut = clean.slice(0, max);
  const space = cut.lastIndexOf(" ");
  const head = space > max / 2 ? cut.slice(0, space) : cut;
  return `${head.replace(/[\s.,;:!?-]+$/, "")}…`;
}

const DECIDED_WORD: Partial<Record<ChangesetSummary["status"], string>> = {
  applied: "applied",
  rejected: "rejected",
  reverted: "undone",
};

/**
 * Where the task's changes stand now, once every one of them is decided (applied, rejected
 * or undone); null while any change is still open. The task's own report was written before
 * the review and can say "for your approval", so the card states the current outcome.
 */
export function decidedChangesText(changesets: readonly ChangesetSummary[]): string | null {
  // Undo creates a reverting changeset; the original's "reverted" status already tells it.
  const own = changesets.filter((changeset) => !changeset.reverts_changeset_id);
  if (own.length === 0) return null;
  const words = own.map((changeset) => DECIDED_WORD[changeset.status]);
  if (words.some((word) => word === undefined)) return null;
  const unique = new Set(words);
  if (unique.size > 1) return "All changes reviewed";
  const [word] = unique;
  return own.length === 1 ? `Change ${word}` : `All ${own.length} changes ${word}`;
}

const STEP_COUNT = 3;
/** How many of the three steps (working, review, done) are reached in each phase. */
const STEPS_REACHED: Record<TaskPhase, number> = {
  working: 1,
  review: 2,
  done: 3,
  failed: 3,
  stopped: 1,
};

/** A thin bar along the top of the card: a sweep while working, filled as the task moves on. */
function TaskProgressBar({ phase }: { phase: TaskPhase | null }) {
  return (
    <span
      aria-hidden="true"
      data-testid="task-progress"
      data-phase={phase ?? "loading"}
      className="bg-muted absolute inset-x-0 top-0 h-0.5 overflow-hidden"
    >
      {phase === "working" || phase === null ? (
        <span className="bg-brand-gradient animate-progress absolute inset-y-0 left-0 w-2/5 rounded-full" />
      ) : (
        <span
          className={cn(
            "ease-soft absolute inset-y-0 left-0 transition-[width] duration-500",
            phase === "review" && "bg-brand-gradient w-2/3",
            phase === "done" && "bg-success w-full",
            phase === "failed" && "bg-destructive/70 w-full",
            phase === "stopped" && "bg-border-strong w-1/3",
          )}
        />
      )}
    </span>
  );
}

/** Three step dots in the header; the current step pulses while it waits on someone. */
function TaskSteps({ phase }: { phase: TaskPhase }) {
  const reached = STEPS_REACHED[phase];
  return (
    <span aria-hidden="true" className="flex items-center gap-1">
      {Array.from({ length: STEP_COUNT }, (_, index) => {
        const done = index < reached;
        const current = index === reached - 1 && (phase === "working" || phase === "review");
        return (
          <span
            key={index}
            className={cn(
              "h-1.5 rounded-full transition-all duration-300",
              current ? "w-3" : "w-1.5",
              !done && "bg-border-strong",
              done && phase === "failed" && "bg-destructive/70",
              done && phase === "stopped" && "bg-muted-foreground/50",
              done && phase === "done" && "bg-success",
              done && (phase === "working" || phase === "review") && "bg-brand-gradient",
              current && "animate-glow",
            )}
          />
        );
      })}
    </span>
  );
}

/**
 * A task started from the chat: plain status, the result, and every change it proposes with
 * Approve / Reject (and Undo after applying), using the same changeset endpoints and cache
 * updates as the review page.
 */
export function TaskCard({ runId, title }: { runId: string; title: string }) {
  const { query } = useRunLive(runId);
  useRefreshChangesetsOn(query.data?.run.status);
  const scope = useWorkspaceScope();
  const readOnly = scope?.role != null && !canEditRole(scope.role);

  let body;
  const phase = query.data ? taskPhase(query.data.run) : null;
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
    // The written answer only. `run.summary` adds step counts and changeset ids for the
    // Details page; the changes themselves are listed below with their own status.
    const result = phase === "done" ? (run.result.answer ?? null) : null;
    const decided = phase === "done" || phase === "review" ? decidedChangesText(changesets) : null;
    body = (
      <>
        <p
          role="status"
          data-testid="task-status"
          data-phase={phase}
          data-run-status={run.status}
          className={cn(
            "flex flex-wrap items-center gap-x-2 gap-y-0.5 text-sm",
            phase === "failed" ? "text-destructive" : "text-muted-foreground",
          )}
        >
          {phase === "working" ? <Spinner label="Working" className="text-accent" /> : null}
          {phase === "review" ? (
            <span aria-hidden="true" className="relative flex size-2">
              <span className="bg-accent/40 absolute inset-0 animate-ping rounded-full" />
              <span className="bg-accent relative size-2 rounded-full" />
            </span>
          ) : null}
          {phase === "stopped" ? (
            <span aria-hidden="true" className="bg-border-strong size-2 rounded-full" />
          ) : null}
          {phase === "done" ? <SuccessCheck /> : null}
          {phase === "failed" ? <AlertTriangle className="size-4" aria-hidden="true" /> : null}
          <span className={cn(phase === "working" && "shimmer-text")}>{taskStatusText(run)}</span>
          {decided ? (
            <span data-testid="task-decided" className="text-foreground">
              <span aria-hidden="true">· </span>
              {decided}
            </span>
          ) : null}
        </p>
        {readOnly ? (
          <p data-testid="task-read-only" className="text-muted-foreground text-xs">
            {VIEWER_TASK_NOTE}
          </p>
        ) : null}
        {result ? (
          <p
            data-testid="task-result"
            className="line-clamp-6 text-sm break-words whitespace-pre-wrap"
          >
            {result}
          </p>
        ) : null}
        {changesets.length > 0 ? (
          <ul className="-mx-4 -mb-4 flex flex-col">
            {changesets.map((changeset) => (
              <li key={changeset.id} className="border-t px-4 py-4">
                <InlineChange changesetId={changeset.id} />
              </li>
            ))}
          </ul>
        ) : null}
      </>
    );
  }

  const request = cleanTaskRequest(title);
  const shortTitle = shortTaskTitle(title);
  return (
    <article
      aria-label={request ? `Task: ${request}` : "Task"}
      data-testid="task-card"
      data-run-id={runId}
      data-phase={phase ?? undefined}
      className={cn(
        "animate-scale-in bg-surface relative flex flex-col gap-3 overflow-hidden rounded-2xl border p-4 shadow-sm transition-shadow duration-300",
        phase === "review" && "shadow-md",
      )}
    >
      <TaskProgressBar phase={query.isError ? "stopped" : phase} />
      <header className="flex items-center justify-between gap-3">
        <h3
          className="flex min-w-0 items-center gap-2.5 text-sm"
          title={request && request !== shortTitle ? request : undefined}
          data-testid="task-title"
        >
          <span className="bg-accent-subtle text-accent flex size-6 shrink-0 items-center justify-center rounded-lg">
            <ListChecks className="size-3.5" aria-hidden="true" />
          </span>
          <span className="shrink-0 font-semibold">Task</span>
          {shortTitle ? (
            <span className="text-muted-foreground min-w-0 truncate">
              <span aria-hidden="true">· </span>
              {shortTitle}
            </span>
          ) : null}
        </h3>
        <span className="flex shrink-0 items-center gap-2.5">
          {phase ? <TaskSteps phase={phase} /> : null}
          <Link
            href={`/delegate/runs/${runId}` as Route}
            data-testid="task-details"
            className="text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:ring-ring -my-1 -mr-1.5 shrink-0 rounded-md px-2 py-1 text-xs font-medium transition-colors outline-none focus-visible:ring-2"
          >
            Details
          </Link>
        </span>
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
      className="flex flex-col gap-3"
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
          <span data-testid="task-applied" className="flex items-center gap-1.5 font-medium">
            <SuccessCheck /> Applied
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
                variant="brand"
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
            className="text-accent hover:bg-accent-subtle focus-visible:ring-ring ml-auto inline-flex h-8 items-center gap-1 rounded-lg px-2.5 text-[0.8125rem] font-medium transition-colors outline-none focus-visible:ring-2"
          >
            Open page
            <ArrowUpRight className="size-3.5" aria-hidden="true" />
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
