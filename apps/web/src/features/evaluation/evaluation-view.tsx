"use client";

import { useQuery } from "@tanstack/react-query";
import { BarChart3 } from "lucide-react";
import { useEffect, useState } from "react";

import { Badge } from "@devasya/ui/components/badge";
import { Button } from "@devasya/ui/components/button";
import { EmptyState } from "@devasya/ui/components/empty-state";
import { Spinner } from "@devasya/ui/components/spinner";
import { cn } from "@devasya/ui/lib/utils";

import { PageHeader } from "@/components/page-header";
import { getEvaluationReport, listEvaluationReports } from "@/lib/api/evaluation";
import type { Report } from "@/lib/api/evaluation-schemas";
import { isApiError } from "@/lib/api/errors";
import { queryKeys } from "@/lib/query-keys";

import { useWorkspaceScope } from "../workspace/use-workspace";
import { BenchmarkSection, TrainingSection } from "./benchmark-training";
import { Section } from "./data-table";
import { fmtMetric, KIND_LABEL } from "./format";
import {
  AblationTable,
  AbstentionTable,
  ByTypeTable,
  ComparisonsTable,
  RerankEffectsTable,
} from "./retrieval-tables";

function Unavailable() {
  return (
    <EmptyState
      icon={BarChart3}
      headingAs="h1"
      title="Not available"
      description="This page is not available for your account."
    />
  );
}

function SummaryChips({ summary }: { summary: Report["summary"] }) {
  const entries = Object.entries(summary);
  if (entries.length === 0) return null;
  return (
    <dl className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-4">
      {entries.map(([key, value]) => (
        <div
          key={key}
          className="bg-surface flex flex-col gap-1 rounded-xl border px-4 py-3 shadow-xs"
        >
          <dt className="text-muted-foreground text-xs first-letter:uppercase">
            {key.replaceAll("_", " ")}
          </dt>
          <dd className="text-base font-semibold tracking-tight break-all tabular-nums">
            {typeof value === "number" ? fmtMetric(value, value >= 100 ? 0 : 3) : value}
          </dd>
        </div>
      ))}
    </dl>
  );
}

function Bullets({ title, items }: { title: string; items: string[] }) {
  if (items.length === 0) return null;
  return (
    <Section title={title}>
      <ul className="text-muted-foreground marker:text-subtle-foreground flex list-disc flex-col gap-1 pl-5 text-sm leading-relaxed">
        {items.map((item) => (
          <li key={item}>{item}</li>
        ))}
      </ul>
    </Section>
  );
}

export function ReportDetail({ report }: { report: Report }) {
  const dataset =
    typeof report.dataset === "object" && report.dataset
      ? `${report.dataset.name} ${report.dataset.version} (${report.dataset.split}): ${report.dataset.num_queries} queries, ${report.dataset.num_pages} pages, ${report.dataset.num_blocks} blocks${report.dataset.synthetic ? ", synthetic" : ""}`
      : (report.dataset ?? null);
  return (
    <div className="flex flex-col gap-10">
      <header className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="text-lg font-semibold tracking-tight">{report.title}</h2>
          <Badge variant="accent">{KIND_LABEL[report.kind] ?? report.kind}</Badge>
        </div>
        <p className="text-muted-foreground text-xs leading-relaxed">
          {new Date(report.created_at).toLocaleString()}
          {dataset ? ` · ${dataset}` : ""}
          {report.environment
            ? ` · ${report.environment.hardware} · ${report.environment.git_sha.slice(0, 7)}${report.environment.git_dirty ? " (uncommitted changes)" : ""}`
            : ""}
        </p>
        <SummaryChips summary={report.summary} />
      </header>
      <Bullets title="Conclusions" items={report.conclusions} />
      {report.modes.length > 0 ? (
        <>
          <AblationTable modes={report.modes} />
          <ByTypeTable modes={report.modes} />
          <ComparisonsTable comparisons={report.comparisons} />
          <RerankEffectsTable effects={report.rerank_effects} />
          <AbstentionTable modes={report.modes} />
        </>
      ) : null}
      <BenchmarkSection sizes={report.benchmarks} />
      {report.training ? <TrainingSection training={report.training} /> : null}
      {report.config?.models.length ? (
        <Section title="Models">
          <ul className="text-muted-foreground text-sm">
            {report.config.models.map((m) => (
              <li key={`${m.role}:${m.name}`}>
                {m.role}: {m.name} @ {m.revision.slice(0, 7)}
                {m.device ? ` (${m.device})` : ""}
              </li>
            ))}
          </ul>
        </Section>
      ) : null}
      <Bullets title="Limitations" items={report.limitations} />
    </div>
  );
}

function ReportPanel({ userId, runId }: { userId: string; runId: string }) {
  const report = useQuery({
    queryKey: [...queryKeys.evaluation(userId), "report", runId],
    queryFn: ({ signal }) => getEvaluationReport(runId, signal),
    retry: false,
  });
  if (report.isPending) {
    return (
      <p className="text-muted-foreground flex items-center gap-2 text-sm">
        <Spinner label="Loading report" /> Loading report…
      </p>
    );
  }
  if (report.isError) {
    return (
      <p role="alert" className="text-destructive text-sm">
        Could not load this report.
      </p>
    );
  }
  return <ReportDetail report={report.data} />;
}

export function EvaluationView() {
  const scope = useWorkspaceScope();
  const userId = scope?.userId ?? null;
  const [picked, setPicked] = useState<string | null>(null);
  useEffect(() => {
    // Deep link from the Responsible AI dashboard: /evaluation?run=<run_id>. Read after
    // mount so server and first client render match.
    const run = new URLSearchParams(window.location.search).get("run");
    // eslint-disable-next-line react-hooks/set-state-in-effect
    if (run) setPicked(run);
  }, []);
  const list = useQuery({
    queryKey: userId ? [...queryKeys.evaluation(userId), "reports"] : ["user", "pending", "eval"],
    queryFn: ({ signal }) => listEvaluationReports(signal),
    enabled: userId !== null,
    retry: false,
  });

  if (list.isPending) {
    return (
      <p className="text-muted-foreground flex items-center gap-2 text-sm">
        <Spinner label="Loading" /> Loading…
      </p>
    );
  }
  // 404 is how the API hides the dashboard; any other failure gets the same neutral state
  // except for retryable errors.
  if (list.isError) {
    if (isApiError(list.error, "not-found")) return <Unavailable />;
    return (
      <div role="alert" className="flex flex-col items-start gap-2 text-sm">
        <p className="text-destructive">Could not load evaluation reports.</p>
        <Button variant="outline" size="sm" onClick={() => void list.refetch()}>
          Retry
        </Button>
      </div>
    );
  }

  const reports = list.data;
  const selected = picked ?? reports[0]?.run_id ?? null;
  return (
    <div className="mx-auto flex w-full max-w-5xl flex-col gap-6">
      <PageHeader
        title="Evaluation"
        description="Retrieval quality on synthetic datasets. Aggregate metrics only."
      />
      {reports.length === 0 ? (
        <EmptyState
          icon={BarChart3}
          title="No reports yet"
          description="Run the evaluation harness to publish a report."
        />
      ) : (
        <div className="grid gap-8 md:grid-cols-[15rem_1fr]">
          <nav aria-label="Reports">
            <ul className="flex flex-col gap-0.5 md:sticky md:top-0">
              {reports.map((r) => (
                <li key={r.run_id}>
                  <button
                    type="button"
                    aria-current={r.run_id === selected ? "true" : undefined}
                    onClick={() => setPicked(r.run_id)}
                    className={cn(
                      "hover:bg-muted focus-visible:ring-ring w-full rounded-lg px-3 py-2 text-left text-sm transition-colors outline-none focus-visible:ring-2",
                      r.run_id === selected && "bg-muted font-medium",
                    )}
                  >
                    <span className="block truncate">{r.title}</span>
                    <span className="text-muted-foreground block truncate text-xs">
                      {KIND_LABEL[r.kind] ?? r.kind} · {new Date(r.created_at).toLocaleString()}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </nav>
          <section aria-label="Report metrics" className="min-w-0">
            {userId && selected ? <ReportPanel userId={userId} runId={selected} /> : null}
          </section>
        </div>
      )}
    </div>
  );
}
