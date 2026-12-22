import { Badge } from "@devasya/ui/components/badge";

import type { Comparison, ModeReport, RerankEffect } from "@/lib/api/evaluation-schemas";

import { DataTable, Section } from "./data-table";
import { fmtMetric, fmtMs, fmtSigned, queryTypes } from "./format";

export function AblationTable({ modes }: { modes: ModeReport[] }) {
  return (
    <Section
      title="Retrieval ablation"
      description="Answerable queries only. Latency is per query on the evaluation machine."
    >
      <DataTable
        caption="Retrieval metrics by mode"
        rows={modes}
        rowKey={(m) => m.name}
        columns={[
          { header: "Mode", cell: (m) => m.name },
          { header: "Queries", cell: (m) => m.scored_queries },
          { header: "Recall@5", cell: (m) => fmtMetric(m.overall["recall@5"]) },
          { header: "Recall@10", cell: (m) => fmtMetric(m.overall["recall@10"]) },
          { header: "MRR@10", cell: (m) => fmtMetric(m.overall["mrr@10"]) },
          { header: "nDCG@10", cell: (m) => fmtMetric(m.overall["ndcg@10"]) },
          { header: "p50 (ms)", cell: (m) => fmtMs(m.latency.p50_ms) },
          { header: "p95 (ms)", cell: (m) => fmtMs(m.latency.p95_ms) },
        ]}
      />
    </Section>
  );
}

export function ByTypeTable({ modes }: { modes: ModeReport[] }) {
  const types = queryTypes(modes);
  if (types.length === 0) return null;
  return (
    <Section title="nDCG@10 by query type" description="One column per mode.">
      <DataTable
        caption="nDCG@10 by query type and mode"
        rows={types}
        rowKey={(t) => t}
        columns={[
          { header: "Query type", cell: (t) => t.replaceAll("_", " ") },
          ...modes.map((m) => ({
            header: m.name,
            cell: (t: string) => fmtMetric(m.by_type[t]?.["ndcg@10"]),
          })),
        ]}
      />
    </Section>
  );
}

export function ComparisonsTable({ comparisons }: { comparisons: Comparison[] }) {
  if (comparisons.length === 0) return null;
  return (
    <Section
      title="Paired comparisons"
      description="Difference candidate minus baseline with a 95% bootstrap confidence interval."
    >
      <DataTable
        caption="Paired comparisons with confidence intervals"
        rows={comparisons}
        rowKey={(c) => `${c.baseline}|${c.candidate}|${c.metric}`}
        columns={[
          { header: "Comparison", cell: (c) => `${c.candidate} vs ${c.baseline}` },
          { header: "Metric", cell: (c) => c.metric },
          { header: "Baseline", cell: (c) => fmtMetric(c.baseline_value) },
          { header: "Candidate", cell: (c) => fmtMetric(c.candidate_value) },
          { header: "Δ", cell: (c) => fmtSigned(c.delta) },
          {
            header: "95% CI",
            cell: (c) => `${fmtSigned(c.ci_low)} to ${fmtSigned(c.ci_high)}`,
          },
          {
            header: "Significant",
            cell: (c) =>
              c.significant ? (
                <Badge variant="success">Yes</Badge>
              ) : (
                <Badge variant="outline">No</Badge>
              ),
          },
        ]}
      />
    </Section>
  );
}

export function RerankEffectsTable({ effects }: { effects: RerankEffect[] }) {
  if (effects.length === 0) return null;
  return (
    <Section
      title="Reranker effect"
      description="How the reranker moved relevant blocks within the top results."
    >
      <DataTable
        caption="Reranker effect on relevant blocks"
        rows={effects}
        rowKey={(e) => `${e.baseline}|${e.candidate}|${e.k}`}
        columns={[
          { header: "Comparison", cell: (e) => `${e.candidate} vs ${e.baseline}` },
          { header: "Top-k", cell: (e) => e.k },
          { header: "Queries", cell: (e) => e.queries },
          { header: "Moved up", cell: (e) => e.moved_up },
          { header: "Moved down", cell: (e) => e.moved_down },
          { header: "Entered", cell: (e) => e.entered },
          { header: "Dropped out", cell: (e) => e.dropped_out },
          { header: "Queries better", cell: (e) => e.improved_queries },
          { header: "Queries worse", cell: (e) => e.worsened_queries },
          { header: "Unchanged", cell: (e) => e.unchanged_queries },
        ]}
      />
    </Section>
  );
}

export function AbstentionTable({ modes }: { modes: ModeReport[] }) {
  const rows = modes.filter((m) => m.abstention);
  if (rows.length === 0) return null;
  return (
    <Section
      title="Abstention probe"
      description="How well the top score separates answerable from unanswerable queries."
    >
      <DataTable
        caption="Abstention probe by mode"
        rows={rows}
        rowKey={(m) => m.name}
        columns={[
          { header: "Mode", cell: (m) => m.name },
          { header: "Score", cell: (m) => m.abstention!.score_name, align: "left" },
          { header: "Threshold", cell: (m) => fmtMetric(m.abstention!.threshold) },
          { header: "Accuracy", cell: (m) => fmtMetric(m.abstention!.accuracy) },
          {
            header: "False abstention",
            cell: (m) => fmtMetric(m.abstention!.false_abstention_rate),
          },
          { header: "False answer", cell: (m) => fmtMetric(m.abstention!.false_answer_rate) },
        ]}
      />
    </Section>
  );
}
