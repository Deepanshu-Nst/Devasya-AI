"use client";

import {
  ArrowLeft,
  CheckCircle2,
  ChevronRight,
  Circle,
  CircleDashed,
  Loader2,
  XCircle,
  ListX,
} from "lucide-react";
import type { Route } from "next";
import Link from "next/link";

import { Badge } from "@devasya/ui/components/badge";
import { Button } from "@devasya/ui/components/button";
import { EmptyState } from "@devasya/ui/components/empty-state";
import { Spinner } from "@devasya/ui/components/spinner";

import type { AgentRunDetail, PlanStep, ToolCall } from "@/lib/api/agents-schemas";
import type { Citation } from "@/lib/api/ask-schemas";
import { isApiError } from "@/lib/api/errors";

import { MarkdownView } from "../ask/markdown-view";
import { ExecutionTraceView, VerificationPanel } from "../workflows/execution-trace";
import { buildTrace } from "../workflows/trace";
import { isMultiAgent, WORKFLOW_LABELS } from "../workflows/workflows";
import { SourceList } from "../ask/source-list";
import { ChangesetReview } from "../changesets/changeset-review";
import { isPending } from "../changesets/status";
import { delegateErrorMessage } from "./messages";
import {
  canCancel,
  canRetry,
  failedStepsText,
  formatDuration,
  reduceProgress,
  runErrorMessage,
  runOutcome,
  STATUS_LABELS,
  stepFailureReason,
  toolLabel,
  type ActivityLine,
  type RunProgress,
} from "./run-state";
import { RunStatusBadge } from "./run-status-badge";
import { useCancelRun, useRetryRun, useRunLive, type Connection } from "./use-delegate";

const STEP_ICON: Record<PlanStep["status"], typeof Circle> = {
  pending: Circle,
  running: Loader2,
  done: CheckCircle2,
  failed: XCircle,
  skipped: CircleDashed,
};
const STEP_LABEL: Record<PlanStep["status"], string> = {
  pending: "Pending",
  running: "In progress",
  done: "Done",
  failed: "Failed",
  skipped: "Skipped",
};

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section
      aria-label={title}
      className="bg-surface animate-fade-rise flex flex-col gap-3 rounded-2xl border p-4 shadow-xs sm:p-5"
    >
      <h2 className="text-sm font-semibold">{title}</h2>
      {children}
    </section>
  );
}

function PlanList({ plan }: { plan: PlanStep[] }) {
  if (plan.length === 0) {
    return (
      <p className="text-muted-foreground text-sm">
        The steps appear once Devasya has planned them.
      </p>
    );
  }
  return (
    <ol className="flex flex-col gap-2" data-testid="plan-steps">
      {plan.map((step) => {
        const Icon = STEP_ICON[step.status];
        return (
          <li
            key={step.index}
            data-step-status={step.status}
            className="flex items-start gap-2 text-sm"
          >
            <Icon
              aria-hidden="true"
              className={`mt-0.5 size-4 shrink-0 ${step.status === "running" ? "animate-spin motion-reduce:animate-none" : ""} ${step.status === "failed" ? "text-destructive" : step.status === "done" ? "text-emerald-600" : "text-muted-foreground"}`}
            />
            <span className="flex flex-col">
              <span>{step.title}</span>
              <span className="text-muted-foreground text-xs">
                {STEP_LABEL[step.status]}
                {step.tool ? (
                  <>
                    {" · "}
                    <span title={step.tool}>{toolLabel(step.tool)}</span>
                  </>
                ) : null}
              </span>
            </span>
          </li>
        );
      })}
    </ol>
  );
}

function ToolActivity({ calls }: { calls: ToolCall[] }) {
  if (calls.length === 0) {
    return <p className="text-muted-foreground text-sm">No tools have been used yet.</p>;
  }
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm" data-testid="tool-activity">
        <caption className="sr-only">Tools used for this task</caption>
        <thead className="text-muted-foreground text-xs">
          <tr>
            <th scope="col" className="py-1 pr-3 font-medium">
              Action
            </th>
            <th scope="col" className="py-1 pr-3 font-medium">
              Permission
            </th>
            <th scope="col" className="py-1 pr-3 font-medium">
              Status
            </th>
            <th scope="col" className="py-1 font-medium">
              Duration
            </th>
          </tr>
        </thead>
        <tbody>
          {calls.map((call) => (
            <tr key={call.id} className="border-t" data-testid="tool-call">
              <td className="py-1.5 pr-3" title={call.tool_name}>
                {toolLabel(call.tool_name)}
              </td>
              <td className="py-1.5 pr-3">{call.permission}</td>
              <td
                className="py-1.5 pr-3"
                title={call.error_code ? `${call.status} (${call.error_code})` : call.status}
              >
                {call.error_code ? stepFailureReason(call.error_code) : call.status}
              </td>
              <td className="py-1.5">{formatDuration(call.duration_ms)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const TONE_CLASS: Record<ActivityLine["tone"], string> = {
  info: "text-muted-foreground",
  success: "text-foreground",
  warning: "text-accent",
  error: "text-destructive",
};

function Activity({
  lines,
  connection,
  finished,
}: {
  lines: ActivityLine[];
  connection: Connection;
  finished: boolean;
}) {
  return (
    <div className="flex flex-col gap-2">
      {connection === "reconnecting" ? (
        <p role="status" className="text-muted-foreground text-xs">
          Live updates were interrupted. Reconnecting…
        </p>
      ) : connection === "offline" ? (
        <p role="status" className="text-muted-foreground text-xs">
          Live updates are unavailable. This page refreshes every few seconds instead.
        </p>
      ) : null}
      {lines.length === 0 ? (
        <p className="text-muted-foreground text-sm">
          {finished ? "No events were recorded." : "Waiting for Devasya to start…"}
        </p>
      ) : (
        // A log region: screen readers announce each real event as it arrives.
        <ol
          role="log"
          aria-live="polite"
          aria-relevant="additions"
          aria-label="Task progress"
          data-testid="run-activity"
          className="flex max-h-72 flex-col gap-1 overflow-y-auto text-sm"
        >
          {lines.map((line) => (
            <li key={line.seq} className={TONE_CLASS[line.tone]} title={line.detail}>
              {line.text}
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}

interface StepFailure {
  key: string;
  title: string;
  reason: string;
  code: string | null;
}

/** Failed plan steps and subtasks with a readable reason each. */
function stepFailures(progress: RunProgress, detail: AgentRunDetail): StepFailure[] {
  const failures: StepFailure[] = progress.plan
    .filter((step) => step.status === "failed")
    .map((step) => {
      const code = progress.stepErrors[step.index] ?? step.error_code ?? null;
      return {
        key: `step-${step.index}`,
        title: step.title || `Step ${step.index + 1}`,
        reason: stepFailureReason(code),
        code,
      };
    });
  for (const subtask of detail.subtasks) {
    if (subtask.status !== "failed") continue;
    failures.push({
      key: `subtask-${subtask.key}`,
      title: subtask.title || subtask.key,
      reason: stepFailureReason(subtask.error_code),
      code: subtask.error_code,
    });
  }
  return failures;
}

function FailureList({ failures }: { failures: StepFailure[] }) {
  if (failures.length === 0) return null;
  return (
    <ul className="flex list-disc flex-col gap-1 pl-5" data-testid="run-step-failures">
      {failures.map((failure) => (
        <li key={failure.key} title={failure.code ?? undefined}>
          <span className="font-medium">{failure.title}:</span> {failure.reason}
        </li>
      ))}
    </ul>
  );
}

function citationMap(citations: readonly Citation[]): ReadonlyMap<string, Citation> {
  return new Map(citations.map((c) => [c.ref, c]));
}

export function RunDetail({ runId }: { runId: string }) {
  const { query, events, connection, resume } = useRunLive(runId);
  const cancel = useCancelRun();
  const retry = useRetryRun();

  if (query.isPending) {
    return (
      <p className="text-muted-foreground flex items-center gap-2 text-sm">
        <Spinner label="Loading task" /> Loading task…
      </p>
    );
  }
  if (query.isError) {
    // Missing runs and other people's runs are indistinguishable by design (404).
    if (isApiError(query.error, "not-found")) {
      return (
        <EmptyState
          icon={ListX}
          headingAs="h1"
          title="Task not found"
          description="This task does not exist, or you do not have access to it."
          actions={
            <Button asChild variant="outline">
              <Link href="/conversations">Back to conversations</Link>
            </Button>
          }
        />
      );
    }
    return (
      <div role="alert" className="flex flex-col items-start gap-2 text-sm">
        <p className="text-destructive">{delegateErrorMessage(query.error)}</p>
        <Button variant="outline" size="sm" onClick={() => void query.refetch()}>
          Retry
        </Button>
      </div>
    );
  }

  const detail: AgentRunDetail = query.data;
  const { run } = detail;
  const progress: RunProgress = reduceProgress(run, events);
  const status = progress.status;
  const pendingChangesets = detail.changesets.filter((c) => isPending(c.status));
  const waitingCount = pendingChangesets.length || progress.awaitingChangesetIds.length;
  const controlError = cancel.isError ? cancel.error : retry.isError ? retry.error : null;
  const citations = run.result.citations;
  const finished = status === "completed" || status === "failed" || status === "cancelled";
  const multiAgent = isMultiAgent(run.workflow);
  const trace = multiAgent ? buildTrace(detail.subtasks, events) : null;
  const resultText = run.summary ?? run.result.answer;
  const outcome = runOutcome(run, status);
  const failures = outcome.kind === "none" ? [] : stepFailures(progress, detail);

  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-4" data-testid="run-detail">
      <Link
        href="/ask"
        className="text-muted-foreground hover:text-foreground flex w-fit items-center gap-1 text-sm"
      >
        <ArrowLeft className="size-4" aria-hidden="true" /> Home
      </Link>

      <header className="flex flex-col gap-3">
        <h1 className="text-xl font-semibold tracking-tight break-words" data-testid="run-request">
          {run.request}
        </h1>
        <div className="flex flex-wrap items-center gap-2">
          <RunStatusBadge status={status} outcome={outcome.kind} />
          {/* Announces status changes only: the text is the server-derived status. */}
          <span role="status" aria-live="polite" className="sr-only" data-testid="run-status-live">
            Task status: {STATUS_LABELS[status]}
          </span>
          {canCancel(status) ? (
            <Button
              variant="outline"
              size="sm"
              disabled={cancel.isPending}
              onClick={() => cancel.mutate(run.id)}
              data-testid="run-cancel"
            >
              {cancel.isPending ? "Cancelling…" : "Cancel task"}
            </Button>
          ) : null}
          {canRetry(status) ? (
            <Button
              size="sm"
              disabled={retry.isPending}
              onClick={() => retry.mutate(run.id, { onSuccess: resume })}
              data-testid="run-retry"
            >
              {retry.isPending ? "Retrying…" : "Retry"}
            </Button>
          ) : null}
        </div>
        {controlError ? (
          <p role="alert" className="text-destructive text-sm">
            {delegateErrorMessage(controlError)}
          </p>
        ) : null}
      </header>

      {status === "waiting_approval" ? (
        <div
          role="region"
          aria-label="Waiting for your approval"
          data-testid="run-waiting-approval"
          className="border-accent/50 bg-accent-subtle flex flex-col gap-1 rounded-lg border p-4 text-sm"
        >
          <p className="font-medium">Waiting for your approval</p>
          <p className="text-muted-foreground">
            Devasya proposed {waitingCount} {waitingCount === 1 ? "change" : "changes"}. It
            continues after you approve or reject {waitingCount === 1 ? "it" : "them"}.
          </p>
          <ul className="flex flex-col gap-1">
            {pendingChangesets.map((changeset) => (
              <li key={changeset.id}>
                <Link
                  href={`/delegate/changesets/${changeset.id}` as Route}
                  className="text-accent underline-offset-2 hover:underline"
                >
                  Review: {changeset.summary || "proposed change"}
                </Link>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {outcome.kind === "all_failed" ? (
        <div
          role="alert"
          data-testid="run-error"
          data-outcome="all_failed"
          className="border-destructive/50 bg-destructive/10 flex flex-col gap-2 rounded-lg border p-4 text-sm"
        >
          <p className="font-medium">None of the steps succeeded</p>
          <p>{failedStepsText(outcome.failed, outcome.total)}. Nothing was changed.</p>
          <FailureList failures={failures} />
          {canRetry(status) ? (
            <p className="text-muted-foreground">
              Retrying continues from the last saved step once the cause is fixed.
            </p>
          ) : null}
        </div>
      ) : status === "failed" ? (
        <div
          role="alert"
          data-testid="run-error"
          className="border-destructive/50 bg-destructive/10 flex flex-col gap-2 rounded-lg border p-4 text-sm"
        >
          <p className="font-medium">The task failed</p>
          <p>{runErrorMessage(progress.error?.code ?? run.error_code)}</p>
          {progress.limitReached ? <p>Limit reached: {progress.limitReached}.</p> : null}
          <p className="text-muted-foreground">
            Retrying continues from the last saved step. Changes already proposed stay for review.
          </p>
        </div>
      ) : null}

      {outcome.kind === "partial" ? (
        <div
          role="status"
          data-testid="run-partial"
          className="flex flex-col gap-2 rounded-lg border border-amber-500/50 bg-amber-500/10 p-4 text-sm"
        >
          <p className="font-medium">Completed with issues</p>
          <p>{failedStepsText(outcome.failed, outcome.total)}. The rest finished normally.</p>
          <FailureList failures={failures} />
        </div>
      ) : null}

      {status === "cancelled" ? (
        <p role="status" className="text-muted-foreground text-sm">
          This task was cancelled. Changes Devasya already proposed stay pending until you decide on
          them.
        </p>
      ) : null}

      {resultText ? (
        <Section title="Result">
          <div data-testid="run-summary">
            <MarkdownView
              text={resultText}
              citations={citationMap(citations)}
              conversationId={null}
            />
          </div>
          <SourceList citations={citations} conversationId={null} />
        </Section>
      ) : null}

      <section aria-label="Proposed changes" className="flex flex-col gap-3">
        <h2 className="flex items-center gap-2 text-sm font-semibold">
          Proposed changes <Badge variant="outline">{detail.changesets.length}</Badge>
        </h2>
        {detail.changesets.length === 0 ? (
          <p className="text-muted-foreground text-sm">
            {finished ? "Devasya did not propose any changes." : "No changes proposed yet."}
          </p>
        ) : (
          detail.changesets.map((changeset) => (
            <div key={changeset.id} className="flex flex-col gap-1">
              <ChangesetReview changesetId={changeset.id} headingLevel={3} />
              <Link
                href={`/delegate/changesets/${changeset.id}` as Route}
                className="text-muted-foreground hover:text-foreground w-fit text-xs underline-offset-2 hover:underline"
              >
                Open on its own page
              </Link>
            </div>
          ))
        )}
      </section>

      {/* How Devasya worked: steps, checks, live progress and tools. Collapsed by default. */}
      <details
        data-testid="run-details"
        className="group bg-surface rounded-xl border [&_summary::-webkit-details-marker]:hidden"
      >
        <summary className="focus-visible:ring-ring flex cursor-pointer list-none items-center gap-2 rounded-xl p-4 text-sm font-semibold outline-none focus-visible:ring-2">
          <ChevronRight
            aria-hidden="true"
            className="text-muted-foreground size-4 transition-transform group-open:rotate-90"
          />
          Details
        </summary>
        <div className="flex flex-col gap-4 px-4 pb-4">
          <p className="text-muted-foreground text-xs">
            Approach:{" "}
            <span data-testid="run-workflow" data-workflow={run.workflow}>
              {WORKFLOW_LABELS[run.workflow]}
            </span>
          </p>
          {trace ? (
            <>
              <Section title="Steps">
                <ExecutionTraceView trace={trace} finished={finished} />
              </Section>
              <Section title="Checks">
                <VerificationPanel result={trace.verification} />
              </Section>
            </>
          ) : (
            <Section title="Steps">
              <PlanList plan={progress.plan} />
            </Section>
          )}

          <Section title="Progress">
            <Activity lines={progress.activity} connection={connection} finished={finished} />
          </Section>

          <Section title="Tools used">
            <ToolActivity calls={detail.tool_calls} />
          </Section>
        </div>
      </details>
    </div>
  );
}
