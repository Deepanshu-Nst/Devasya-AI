"use client";

import { ShieldCheck } from "lucide-react";
import type { Route } from "next";
import Link from "next/link";
import { useState, type ReactNode } from "react";

import { Badge } from "@devasya/ui/components/badge";
import { Button } from "@devasya/ui/components/button";
import { EmptyState } from "@devasya/ui/components/empty-state";
import { Spinner } from "@devasya/ui/components/spinner";

import { PageHeader } from "@/components/page-header";
import { isApiError } from "@/lib/api/errors";
import type {
  EvaluationSummary,
  ModelArtifact,
  RaiOverview,
  SecurityEvent,
} from "@/lib/api/responsible-ai-schemas";

import { DataTable, type Column } from "../evaluation/data-table";
import { useWorkspaceScope } from "../workspace/use-workspace";
import {
  useRaiEvaluations,
  useRaiModels,
  useRaiOverview,
  useSecurityEvents,
} from "./use-responsible-ai";

export const SECURITY_CATEGORIES = [
  "prompt_injection",
  "tool_denied",
  "ssrf_blocked",
  "approval_required",
  "unsupported_claim",
  "sensitive_data",
  "rate_limited",
] as const;

const humanize = (key: string) => key.replaceAll("_", " ");

export function shortSha(sha: string | null | undefined, length = 12): string {
  return sha ? sha.slice(0, length) : "–";
}

function formatDate(iso: string | null | undefined): string {
  if (!iso) return "–";
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleString();
}

function formatValue(value: unknown): string {
  if (typeof value === "number") {
    return Number.isInteger(value) ? String(value) : value.toFixed(3);
  }
  if (typeof value === "boolean") return value ? "yes" : "no";
  if (value === null || value === undefined) return "–";
  return String(value);
}

interface QueryLike<T> {
  isPending: boolean;
  isError: boolean;
  error: unknown;
  data: T | undefined;
  refetch: () => unknown;
}

/** Loading / error / content for one section. 404 inside an owner page means "off". */
function QueryState<T>({
  query,
  label,
  children,
}: {
  query: QueryLike<T>;
  label: string;
  children: (data: T) => ReactNode;
}) {
  if (query.isPending) {
    return (
      <p className="text-muted-foreground flex items-center gap-2 text-sm">
        <Spinner label={`Loading ${label}`} /> Loading {label}…
      </p>
    );
  }
  if (query.isError || query.data === undefined) {
    return (
      <div role="alert" className="flex flex-col items-start gap-2 text-sm" data-testid="rai-error">
        <p className="text-destructive">
          {isApiError(query.error, "not-found")
            ? "Not available on this server."
            : `Could not load ${label}.`}
        </p>
        <Button variant="outline" size="sm" onClick={() => void query.refetch()}>
          Retry
        </Button>
      </div>
    );
  }
  return <>{children(query.data)}</>;
}

function Section({
  title,
  description,
  children,
}: {
  title: string;
  description?: string;
  children: ReactNode;
}) {
  return (
    <section aria-label={title} className="flex flex-col gap-3">
      <div>
        <h2 className="text-base font-semibold">{title}</h2>
        {description ? <p className="text-muted-foreground text-sm">{description}</p> : null}
      </div>
      {children}
    </section>
  );
}

function Card({
  title,
  children,
  testId,
}: {
  title: string;
  children: ReactNode;
  testId?: string;
}) {
  return (
    <section
      aria-label={title}
      className="bg-surface flex flex-col gap-2 rounded-lg border p-4"
      data-testid={testId}
    >
      <h3 className="text-sm font-medium">{title}</h3>
      {children}
    </section>
  );
}

function CountList({ counts, empty }: { counts: Record<string, number>; empty: string }) {
  const entries = Object.entries(counts).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  if (entries.length === 0) return <p className="text-muted-foreground text-sm">{empty}</p>;
  return (
    <dl className="grid grid-cols-[1fr_auto] gap-x-3 gap-y-0.5 text-sm">
      {entries.map(([key, value]) => (
        <div key={key} className="contents">
          <dt className="text-muted-foreground capitalize">{humanize(key)}</dt>
          <dd className="text-right tabular-nums">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

const NOT_REPORTED = <p className="text-muted-foreground text-sm">Not reported by the server.</p>;

export function OverviewCards({ overview }: { overview: RaiOverview }) {
  const days = overview.window_days ?? 30;
  const sec = overview.security_events;
  const runs = overview.agent_runs;
  const ask = overview.ask;
  const graph = overview.graph;
  return (
    <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3" data-testid="rai-overview">
      <Card title={`Security events (last ${days} days)`} testId="rai-security-card">
        {sec ? (
          <>
            {sec.total !== null ? (
              <p className="text-2xl font-semibold tabular-nums">{sec.total}</p>
            ) : null}
            <h4 className="text-muted-foreground text-xs font-medium uppercase">By category</h4>
            <CountList counts={sec.by_category} empty="No security events recorded." />
            <h4 className="text-muted-foreground text-xs font-medium uppercase">By source</h4>
            <CountList counts={sec.by_source} empty="No security events recorded." />
          </>
        ) : (
          NOT_REPORTED
        )}
      </Card>
      <Card title="Agent runs" testId="rai-agent-card">
        {runs ? (
          <>
            <h4 className="text-muted-foreground text-xs font-medium uppercase">Outcomes</h4>
            <CountList counts={runs.by_status} empty="No agent runs yet." />
            <h4 className="text-muted-foreground text-xs font-medium uppercase">
              Verification verdicts
            </h4>
            <CountList counts={runs.verification} empty="No verified runs yet." />
          </>
        ) : (
          NOT_REPORTED
        )}
      </Card>
      <Card title="Ask" testId="rai-ask-card">
        {ask && (ask.abstentions !== null || ask.answers !== null) ? (
          <dl className="grid grid-cols-[1fr_auto] gap-x-3 text-sm">
            {ask.answers !== null ? (
              <div className="contents">
                <dt className="text-muted-foreground">Answers</dt>
                <dd className="text-right tabular-nums">{ask.answers}</dd>
              </div>
            ) : null}
            {ask.abstentions !== null ? (
              <div className="contents">
                <dt className="text-muted-foreground">Abstained (not enough evidence)</dt>
                <dd className="text-right tabular-nums" data-testid="rai-abstentions">
                  {ask.abstentions}
                </dd>
              </div>
            ) : null}
          </dl>
        ) : (
          NOT_REPORTED
        )}
      </Card>
      <Card title="Knowledge graph relationships" testId="rai-graph-card">
        {graph && (graph.inferred !== null || graph.confirmed !== null) ? (
          <dl className="grid grid-cols-[1fr_auto] gap-x-3 text-sm">
            {graph.confirmed !== null ? (
              <div className="contents">
                <dt className="text-muted-foreground">Confirmed</dt>
                <dd className="text-right tabular-nums">{graph.confirmed}</dd>
              </div>
            ) : null}
            {graph.inferred !== null ? (
              <div className="contents">
                <dt className="text-muted-foreground">Inferred (not verified)</dt>
                <dd className="text-right tabular-nums">{graph.inferred}</dd>
              </div>
            ) : null}
            {graph.rejected !== null ? (
              <div className="contents">
                <dt className="text-muted-foreground">Rejected</dt>
                <dd className="text-right tabular-nums">{graph.rejected}</dd>
              </div>
            ) : null}
          </dl>
        ) : (
          NOT_REPORTED
        )}
      </Card>
      <Card title="Retention" testId="rai-retention-card">
        {overview.retention && Object.keys(overview.retention).length > 0 ? (
          <dl className="grid grid-cols-[1fr_auto] gap-x-3 text-sm">
            {Object.entries(overview.retention).map(([key, value]) => (
              <div key={key} className="contents">
                <dt className="text-muted-foreground capitalize">
                  {humanize(key.replace(/_days$/, ""))}
                </dt>
                <dd className="text-right tabular-nums">
                  {typeof value === "number"
                    ? value === 0
                      ? "Kept"
                      : `${value} days`
                    : formatValue(value)}
                </dd>
              </div>
            ))}
          </dl>
        ) : (
          NOT_REPORTED
        )}
        <p className="text-muted-foreground text-xs">Raw voice audio is never stored.</p>
      </Card>
    </div>
  );
}

function detailsText(details: Record<string, unknown>): string {
  const parts = Object.entries(details)
    .filter(([, value]) => value === null || typeof value !== "object")
    .map(([key, value]) => `${humanize(key)}: ${formatValue(value)}`);
  return parts.length > 0 ? parts.join(", ") : "–";
}

const SEVERITY_VARIANT: Record<string, "outline" | "accent" | "destructive"> = {
  low: "outline",
  medium: "accent",
  high: "destructive",
};

const EVENT_COLUMNS: Column<SecurityEvent>[] = [
  { header: "When", align: "left", cell: (e) => formatDate(e.created_at) },
  {
    header: "Category",
    align: "left",
    cell: (e) => <span className="capitalize">{humanize(e.category)}</span>,
  },
  { header: "Source", align: "left", cell: (e) => humanize(e.source) },
  {
    header: "Severity",
    align: "left",
    cell: (e) => <Badge variant={SEVERITY_VARIANT[e.severity] ?? "outline"}>{e.severity}</Badge>,
  },
  {
    header: "Detector",
    align: "left",
    cell: (e) => <span className="font-mono text-xs">{e.detector}</span>,
  },
  {
    header: "Details",
    align: "left",
    cell: (e) => <span className="text-xs">{detailsText(e.details)}</span>,
  },
  {
    header: "Run",
    align: "left",
    cell: (e) =>
      e.run_id ? (
        <Link
          href={`/delegate/runs/${e.run_id}` as Route}
          className="text-accent font-mono text-xs underline-offset-2 hover:underline"
        >
          {e.run_id.slice(0, 8)}
        </Link>
      ) : (
        "–"
      ),
  },
];

/**
 * Keyboard-reachable horizontal scroll area for a wide table (axe
 * `scrollable-region-focusable`). The wrapper scrolls instead of DataTable's own inner div.
 */
function ScrollRegion({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div
      role="region"
      aria-label={`${label} table`}
      tabIndex={0}
      data-testid="rai-scroll-region"
      className="focus-visible:ring-ring overflow-x-auto rounded-lg outline-none focus-visible:ring-2 [&>div]:w-max [&>div]:min-w-full [&>div]:overflow-visible"
    >
      {children}
    </div>
  );
}

export function SecurityEventsTable({ events }: { events: SecurityEvent[] }) {
  if (events.length === 0) {
    return (
      <p className="text-muted-foreground text-sm" data-testid="rai-events-empty">
        No security events recorded.
      </p>
    );
  }
  return (
    <div data-testid="rai-events">
      <ScrollRegion label="Security events">
        <DataTable
          caption="Security events"
          columns={EVENT_COLUMNS}
          rows={events}
          rowKey={(e) => String(e.id)}
        />
      </ScrollRegion>
    </div>
  );
}

function ModelState({ model }: { model: ModelArtifact }) {
  const badges: ReactNode[] = [];
  if (model.active === true)
    badges.push(
      <Badge key="a" variant="success">
        Active
      </Badge>,
    );
  else if (model.loaded === true)
    badges.push(
      <Badge key="l" variant="secondary">
        Loaded
      </Badge>,
    );
  else if (model.active === false || model.loaded === false)
    badges.push(
      <Badge key="i" variant="outline">
        Not in use
      </Badge>,
    );
  if (model.valid === true)
    badges.push(
      <Badge key="v" variant="outline">
        Checksum OK
      </Badge>,
    );
  if (model.valid === false)
    badges.push(
      <Badge key="x" variant="destructive">
        Checksum mismatch
      </Badge>,
    );
  return badges.length > 0 ? <span className="flex flex-wrap gap-1">{badges}</span> : <>–</>;
}

function MetricList({ metrics }: { metrics: Record<string, unknown> }) {
  const entries = Object.entries(metrics).slice(0, 6);
  if (entries.length === 0) return <>–</>;
  return (
    <span className="flex flex-col text-xs">
      {entries.map(([key, value]) => (
        <span key={key}>
          {key}: <span className="tabular-nums">{formatValue(value)}</span>
        </span>
      ))}
    </span>
  );
}

const MODEL_COLUMNS: Column<ModelArtifact>[] = [
  { header: "Task", align: "left", cell: (m) => humanize(m.task) },
  { header: "Name", align: "left", cell: (m) => m.name },
  {
    header: "Version",
    align: "left",
    cell: (m) => <span className="font-mono text-xs">{m.version}</span>,
  },
  { header: "Base model", align: "left", cell: (m) => m.base_model ?? "–" },
  { header: "Dataset", align: "left", cell: (m) => m.dataset_version ?? "–" },
  {
    header: "SHA-256",
    align: "left",
    cell: (m) => (
      <span className="font-mono text-xs" title={m.sha256 ?? undefined}>
        {shortSha(m.sha256)}
      </span>
    ),
  },
  { header: "Metrics", align: "left", cell: (m) => <MetricList metrics={m.metrics} /> },
  { header: "State", align: "left", cell: (m) => <ModelState model={m} /> },
];

export function ModelsTable({ models }: { models: ModelArtifact[] }) {
  if (models.length === 0) {
    return (
      <p className="text-muted-foreground text-sm" data-testid="rai-models-empty">
        No trained model artifacts are registered. The base models from the server settings are in
        use.
      </p>
    );
  }
  return (
    <div data-testid="rai-models">
      <ScrollRegion label="Model registry">
        <DataTable
          caption="Model registry"
          columns={MODEL_COLUMNS}
          rows={models}
          rowKey={(m) => `${m.task}:${m.name}:${m.version}`}
        />
      </ScrollRegion>
    </div>
  );
}

const EVAL_COLUMNS: Column<EvaluationSummary>[] = [
  { header: "Kind", align: "left", cell: (r) => humanize(r.kind) },
  {
    header: "Run",
    align: "left",
    cell: (r) => (
      <Link
        href={`/evaluation?run=${encodeURIComponent(r.run_id)}` as Route}
        className="text-accent font-mono text-xs underline-offset-2 hover:underline"
      >
        {r.run_id}
      </Link>
    ),
  },
  {
    header: "Dataset",
    align: "left",
    cell: (r) => (
      <span>
        {[r.dataset, r.dataset_version].filter(Boolean).join(" ") || "–"}
        {r.synthetic === true ? <span className="text-muted-foreground"> (synthetic)</span> : null}
      </span>
    ),
  },
  {
    header: "Git SHA",
    align: "left",
    cell: (r) => <span className="font-mono text-xs">{shortSha(r.git_sha, 7)}</span>,
  },
  { header: "Date", align: "left", cell: (r) => formatDate(r.created_at) },
  { header: "Summary", align: "left", cell: (r) => <MetricList metrics={r.summary} /> },
];

export function EvaluationsTable({ reports }: { reports: EvaluationSummary[] }) {
  if (reports.length === 0) {
    return (
      <p className="text-muted-foreground text-sm" data-testid="rai-evaluations-empty">
        No evaluation reports yet. Run the evaluation targets to publish them.
      </p>
    );
  }
  return (
    <div className="flex flex-col gap-1" data-testid="rai-evaluations">
      <ScrollRegion label="Latest evaluation report per kind">
        <DataTable
          caption="Latest evaluation report per kind"
          columns={EVAL_COLUMNS}
          rows={reports}
          rowKey={(r) => `${r.kind}:${r.run_id}`}
        />
      </ScrollRegion>
      <p className="text-muted-foreground text-xs">
        Reports use synthetic datasets only. The run link opens the evaluation dashboard where it is
        enabled for your account.
      </p>
    </div>
  );
}

export const KNOWN_LIMITATIONS: readonly string[] = [
  "Prompt-injection screening is pattern based and deterministic. It reduces risk but cannot catch every attack, so agents still need approval for every workspace change.",
  "Grounding checks compare claims with cited evidence. A claim can pass the check and still be wrong if the source itself is wrong.",
  "Knowledge-graph relationships are extracted automatically. Inferred relationships are not verified and are never used as citations.",
  "Evaluation numbers come from small synthetic datasets. They show relative behaviour, not accuracy on your own data.",
  "Fairness and bias evaluations cover the synthetic test cases only.",
  "Security events store sanitized summaries without content, so an event cannot be replayed from its record.",
];

function Unavailable() {
  return (
    <EmptyState
      icon={ShieldCheck}
      headingAs="h1"
      title="Not available"
      description="The Responsible AI dashboard is available to workspace owners only."
      data-testid="rai-unavailable"
    />
  );
}

function EventsSection() {
  const [category, setCategory] = useState<string>("");
  const events = useSecurityEvents(category || null);
  return (
    <Section
      title="Security events"
      description="Detections and denials: prompt injection, tool denials, blocked requests and unsupported claims. Details are sanitized and never include content."
    >
      <label className="flex w-fit items-center gap-2 text-sm">
        Category
        <select
          value={category}
          onChange={(event) => setCategory(event.target.value)}
          className="bg-surface-muted h-8 rounded-md border px-2 text-sm"
          data-testid="rai-category"
        >
          <option value="">All</option>
          {SECURITY_CATEGORIES.map((c) => (
            <option key={c} value={c}>
              {humanize(c)}
            </option>
          ))}
        </select>
      </label>
      <QueryState query={events} label="security events">
        {(data) => <SecurityEventsTable events={data} />}
      </QueryState>
    </Section>
  );
}

export function ResponsibleAiView() {
  const scope = useWorkspaceScope();
  const overview = useRaiOverview();
  const models = useRaiModels();
  const evaluations = useRaiEvaluations();

  if (!scope) {
    return (
      <p className="text-muted-foreground flex items-center gap-2 text-sm">
        <Spinner label="Loading workspace" /> Loading…
      </p>
    );
  }
  if (scope.role !== "owner") return <Unavailable />;
  // The overview answers 404 when the dashboard is off for this workspace.
  if (overview.isError && isApiError(overview.error, "not-found")) return <Unavailable />;

  return (
    <div className="mx-auto flex w-full max-w-6xl flex-col gap-8">
      <PageHeader
        title="Responsible AI"
        description="Safety signals, model versions and evaluation results for this workspace. Every number comes from stored records or report files."
      />
      <Section title="Overview">
        <QueryState query={overview} label="the overview">
          {(data) => <OverviewCards overview={data} />}
        </QueryState>
      </Section>
      <EventsSection />
      <Section
        title="Models"
        description="Registered model artifacts with their checksums and whether the server uses them."
      >
        <QueryState query={models} label="models">
          {(data) => <ModelsTable models={data} />}
        </QueryState>
      </Section>
      <Section title="Evaluations" description="The latest report of each kind.">
        <QueryState query={evaluations} label="evaluations">
          {(data) => <EvaluationsTable reports={data} />}
        </QueryState>
      </Section>
      <Section
        title="Known limitations"
        description="Written guidance about what these safeguards do not cover. Not a measurement."
      >
        <ul className="text-muted-foreground list-disc pl-5 text-sm" data-testid="rai-limitations">
          {KNOWN_LIMITATIONS.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      </Section>
    </div>
  );
}
