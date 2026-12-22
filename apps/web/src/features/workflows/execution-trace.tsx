"use client";

import {
  ArrowRight,
  CheckCircle2,
  Circle,
  CircleDashed,
  CornerDownRight,
  Loader2,
  MinusCircle,
  XCircle,
} from "lucide-react";

import { Badge } from "@devasya/ui/components/badge";

import { runErrorMessage, stepFailureReason } from "../delegate/run-state";
import { describeOutput, type OutputSection } from "./subtask-output";
import {
  agentLabel,
  formatConfidence,
  SUBTASK_STATUS_LABELS,
  VERDICT_LABELS,
  type ExecutionTrace,
  type SubtaskStatus,
  type TraceSubtask,
  type VerificationResult,
} from "./trace";

const STATUS_ICON: Record<SubtaskStatus, typeof Circle> = {
  pending: Circle,
  running: Loader2,
  done: CheckCircle2,
  failed: XCircle,
  skipped: CircleDashed,
  cancelled: MinusCircle,
};

const STATUS_TONE: Record<SubtaskStatus, string> = {
  pending: "text-muted-foreground",
  running: "text-accent",
  done: "text-emerald-600",
  failed: "text-destructive",
  skipped: "text-muted-foreground",
  cancelled: "text-muted-foreground",
};

/** Tool failures get the step reason; run-level codes (llm_timeout, …) the run message. */
function subtaskErrorMessage(code: string): string {
  const step = stepFailureReason(code);
  return step === stepFailureReason(null) ? runErrorMessage(code) : step;
}

function Refs({ refs }: { refs?: string[] }) {
  if (!refs || refs.length === 0) return null;
  return (
    <span
      className="text-muted-foreground ml-1 inline-flex gap-1"
      aria-label={`Sources ${refs.join(", ")}`}
    >
      {refs.map((ref) => (
        <span key={ref} className="bg-surface rounded border px-1 text-[10px]" aria-hidden="true">
          {ref}
        </span>
      ))}
    </span>
  );
}

/** Summary text, facts, lists and sources of a subtask, in plain language. */
export function SubtaskOutputView({ sections }: { sections: OutputSection[] }) {
  return (
    <div className="flex flex-col gap-1.5 text-xs" data-testid="subtask-output">
      {sections.map((section) =>
        section.kind === "text" ? (
          <div key={section.label}>
            <span className="text-muted-foreground">{section.label}: </span>
            <span className="break-words whitespace-pre-wrap">{section.text}</span>
          </div>
        ) : (
          <div key={section.label}>
            <p className="text-muted-foreground">{section.label}</p>
            <ul className="list-disc pl-5">
              {section.items.map((item, index) => (
                <li key={`${index}:${item.text}`} className="break-words">
                  {item.text}
                  {item.note ? <span className="text-muted-foreground"> ({item.note})</span> : null}
                  <Refs refs={item.refs} />
                </li>
              ))}
            </ul>
          </div>
        ),
      )}
    </div>
  );
}

function SubtaskItem({ subtask }: { subtask: TraceSubtask }) {
  const Icon = STATUS_ICON[subtask.status];
  const sections = describeOutput(subtask.output);
  const hasOutput = Object.keys(subtask.output).length > 0;
  return (
    <li
      data-testid="subtask"
      data-subtask-key={subtask.key}
      data-subtask-status={subtask.status}
      className="bg-surface-muted flex flex-col gap-1.5 rounded-md border p-3 text-sm"
      style={{ marginInlineStart: `${Math.min(subtask.level, 4) * 0.75}rem` }}
    >
      <div className="flex items-start gap-2">
        <Icon
          aria-hidden="true"
          className={`mt-0.5 size-4 shrink-0 ${STATUS_TONE[subtask.status]} ${subtask.status === "running" ? "animate-spin motion-reduce:animate-none" : ""}`}
        />
        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
          <span className="font-medium break-words">{subtask.title}</span>
          <span className="text-muted-foreground flex flex-wrap gap-x-2 text-xs">
            <span data-testid="subtask-status">{SUBTASK_STATUS_LABELS[subtask.status]}</span>
            <span className="font-mono">{subtask.key}</span>
            {subtask.attempts > 1 ? <span>{subtask.attempts} attempts</span> : null}
            {subtask.attempts === 1 ? <span>1 attempt</span> : null}
          </span>
        </div>
      </div>
      {subtask.dependsOn.length > 0 ? (
        <p
          className="text-muted-foreground flex flex-wrap items-center gap-1 text-xs"
          data-testid="subtask-depends"
        >
          <CornerDownRight className="size-3.5" aria-hidden="true" />
          <span>Depends on</span>
          {subtask.dependsOn.map((dep, index) => (
            <span key={dep.key} className="inline-flex items-center gap-1">
              <span className="bg-surface rounded border px-1 font-mono">{dep.key}</span>
              <span>
                ({dep.missing ? "not listed" : SUBTASK_STATUS_LABELS[dep.status ?? "pending"]})
              </span>
              {index < subtask.dependsOn.length - 1 ? <span aria-hidden="true">,</span> : null}
            </span>
          ))}
        </p>
      ) : null}
      {subtask.errorCode ? (
        <p
          className="text-destructive text-xs"
          data-testid="subtask-error"
          title={subtask.errorCode}
        >
          {subtaskErrorMessage(subtask.errorCode)}
        </p>
      ) : null}
      {sections.length > 0 ? <SubtaskOutputView sections={sections} /> : null}
      {hasOutput ? (
        <details className="text-xs" data-testid="subtask-technical">
          <summary className="text-muted-foreground hover:text-foreground w-fit cursor-pointer">
            Technical details
          </summary>
          <pre className="bg-surface mt-1 max-h-60 overflow-auto rounded border p-2 font-mono text-[11px] break-words whitespace-pre-wrap">
            {JSON.stringify(subtask.output, null, 2)}
          </pre>
        </details>
      ) : null}
    </li>
  );
}

const VERDICT_VARIANT = { pass: "success", revise: "accent", fail: "destructive" } as const;

export function VerificationPanel({ result }: { result: VerificationResult | null }) {
  if (!result) {
    return (
      <p className="text-muted-foreground text-sm" data-testid="verification-pending">
        No verification result yet.
      </p>
    );
  }
  return (
    <div className="flex flex-col gap-2 text-sm" data-testid="verification">
      <div className="flex flex-wrap items-center gap-2">
        <Badge
          variant={VERDICT_VARIANT[result.verdict]}
          data-testid="verification-verdict"
          data-verdict={result.verdict}
        >
          Verdict: {VERDICT_LABELS[result.verdict]}
        </Badge>
        <span className="text-muted-foreground text-xs" data-testid="verification-confidence">
          Confidence: {formatConfidence(result.confidence)}
        </span>
        <span className="text-muted-foreground text-xs">
          {result.unsupportedCount === 0
            ? "No unsupported claims"
            : `${result.unsupportedCount} unsupported ${result.unsupportedCount === 1 ? "claim" : "claims"}`}
        </span>
      </div>
      {result.unsupportedClaims.length > 0 ? (
        <ul
          aria-label="Unsupported claims"
          className="text-muted-foreground list-disc pl-5 text-xs"
          data-testid="unsupported-claims"
        >
          {result.unsupportedClaims.map((claim, index) => (
            <li key={`${index}:${claim}`}>{claim}</li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

/** Subtasks grouped by agent, with dependencies, status, attempts and errors. */
export function ExecutionTraceView({
  trace,
  finished,
}: {
  trace: ExecutionTrace;
  finished: boolean;
}) {
  if (trace.groups.length === 0) {
    return (
      <p className="text-muted-foreground text-sm" data-testid="trace-empty">
        {finished
          ? "The supervisor recorded no subtasks."
          : "Subtasks appear once the supervisor has split the request."}
      </p>
    );
  }
  return (
    <div className="flex flex-col gap-4" data-testid="execution-trace">
      <p className="text-muted-foreground text-xs">
        {trace.finishedCount} of {trace.subtaskCount}{" "}
        {trace.subtaskCount === 1 ? "subtask" : "subtasks"} finished.
      </p>
      {trace.groups.map((group) => (
        <section
          key={group.agent}
          aria-label={`${group.label} agent`}
          data-testid="agent-group"
          data-agent={group.agent}
          className="flex flex-col gap-2"
        >
          <div>
            <h3 className="text-sm font-medium">
              {group.label}{" "}
              <span className="text-muted-foreground font-normal">({group.subtasks.length})</span>
            </h3>
            {group.description ? (
              <p className="text-muted-foreground text-xs">{group.description}</p>
            ) : null}
          </div>
          <ol className="flex flex-col gap-2">
            {group.subtasks.map((subtask) => (
              <SubtaskItem key={subtask.key} subtask={subtask} />
            ))}
          </ol>
        </section>
      ))}
      {trace.routes.length > 0 ? (
        <section aria-label="Routing" className="flex flex-col gap-1">
          <h3 className="text-sm font-medium">Routing</h3>
          <ol className="text-muted-foreground flex flex-col gap-1 text-xs" data-testid="routes">
            {trace.routes.map((route) => (
              <li key={route.seq} className="flex flex-wrap items-center gap-1">
                {agentLabel(route.from)} <ArrowRight className="size-3" aria-label="to" />{" "}
                {agentLabel(route.to)}
                {route.reason ? <span>· {route.reason}</span> : null}
              </li>
            ))}
          </ol>
        </section>
      ) : null}
    </div>
  );
}
