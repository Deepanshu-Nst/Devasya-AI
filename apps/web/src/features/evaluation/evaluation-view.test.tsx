import { render, screen, within } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

import { reportListSchema, reportSchema } from "@/lib/api/evaluation-schemas";

import { ReportDetail } from "./evaluation-view";

// Fixtures are trimmed copies of real ml/evaluation/reports/*/report.json files
// (aggregate numbers and synthetic query ids only).
function fixture(name: string): unknown {
  return JSON.parse(
    readFileSync(join(process.cwd(), "src/features/evaluation/fixtures", name), "utf8"),
  );
}

describe("report schemas", () => {
  it("parses a real retrieval report", () => {
    const report = reportSchema.parse(fixture("retrieval.trimmed.json"));
    expect(report.kind).toBe("retrieval");
    expect(report.modes.map((m) => m.name)).toEqual(["lexical", "hybrid+rerank"]);
    expect(report.modes[0]!.overall["ndcg@10"]).toBeCloseTo(0.6574, 3);
    expect(report.modes[0]!.latency.p95_ms).toBeCloseTo(34.624, 3);
    expect(report.comparisons.length).toBeGreaterThan(0);
  });

  it("parses benchmark and training reports", () => {
    const bench = reportSchema.parse(fixture("benchmark.json"));
    expect(bench.benchmarks[0]!.blocks).toBe(100);
    expect(bench.benchmarks[0]!.latency["hybrid"]!.p50_ms).toBeCloseTo(94.795, 3);
    const training = reportSchema.parse(fixture("training.json"));
    expect(training.training?.train_examples).toBe(255);
  });

  it("parses an answer-quality report, whose config is not a retrieval config", () => {
    const report = reportSchema.parse({
      run_id: "answers-mock-20261218T190545Z-6db8ded",
      kind: "answers",
      created_at: "2026-12-18T19:05:45Z",
      title: "Answer quality (mock)",
      dataset: "lumora-answers",
      config: { ask_answer_mode: "hybrid", min_rerank_score: 0.5 },
      summary: { queries: 12, citation_precision: 0.82 },
    });
    expect(report.config).toBeNull();
    expect(report.summary.citation_precision).toBe(0.82);
  });

  it("rejects a report that is not shaped like one", () => {
    expect(reportSchema.safeParse({ run_id: "x" }).success).toBe(false);
  });

  it("parses the list envelope", () => {
    const list = reportListSchema.parse({
      reports: [
        {
          run_id: "retrieval-1",
          created_at: "2026-12-18T18:34:22.596997Z",
          kind: "retrieval",
          title: "t",
          dataset: "workspace-eval",
          dataset_version: "1.0.0",
          summary: { best_mode: "hybrid+rerank", "best_ndcg@10": 0.8623 },
        },
      ],
    });
    expect(list.reports).toHaveLength(1);
  });
});

describe("ReportDetail", () => {
  it("renders the ablation table, per-type nDCG and comparisons without inventing values", () => {
    render(<ReportDetail report={reportSchema.parse(fixture("retrieval.trimmed.json"))} />);
    const ablation = screen.getByRole("table", { name: "Retrieval metrics by mode" });
    const lexical = within(ablation).getByRole("row", { name: /lexical/ });
    expect(within(lexical).getByText("0.657")).toBeInTheDocument(); // nDCG@10
    expect(within(lexical).getByText("0.831")).toBeInTheDocument(); // recall@10
    expect(within(lexical).getByText("11.2")).toBeInTheDocument(); // p50 ms
    expect(
      screen.getByRole("table", { name: "nDCG@10 by query type and mode" }),
    ).toBeInTheDocument();
    const comparisons = screen.getByRole("table", {
      name: "Paired comparisons with confidence intervals",
    });
    expect(within(comparisons).getAllByText("Yes").length).toBeGreaterThan(0);
  });

  it("renders benchmark and training reports", () => {
    const { unmount } = render(
      <ReportDetail report={reportSchema.parse(fixture("benchmark.json"))} />,
    );
    expect(screen.getByRole("table", { name: "Index cost by corpus size" })).toBeInTheDocument();
    unmount();
    render(<ReportDetail report={reportSchema.parse(fixture("training.json"))} />);
    expect(screen.getByRole("table", { name: "Reranker fine-tuning summary" })).toBeInTheDocument();
  });
});
