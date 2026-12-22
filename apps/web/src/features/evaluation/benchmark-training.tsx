import type { BenchmarkSize, TrainingSummary } from "@/lib/api/evaluation-schemas";

import { DataTable, Section } from "./data-table";
import { fmtBytes, fmtMs } from "./format";

export function BenchmarkSection({ sizes }: { sizes: BenchmarkSize[] }) {
  if (sizes.length === 0) return null;
  const systems = [...new Set(sizes.flatMap((s) => Object.keys(s.latency)))];
  return (
    <>
      <Section
        title="Cost by corpus size"
        description="Generated blocks on one machine. Measures cost, not retrieval quality."
      >
        <DataTable
          caption="Index cost by corpus size"
          rows={sizes}
          rowKey={(s) => String(s.blocks)}
          columns={[
            { header: "Blocks", cell: (s) => s.blocks.toLocaleString("en-US") },
            { header: "Pages", cell: (s) => s.pages.toLocaleString("en-US") },
            { header: "Index (s)", cell: (s) => s.index_seconds.toFixed(2) },
            { header: "Embed (blocks/s)", cell: (s) => s.embedding_blocks_per_second.toFixed(0) },
            { header: "blocks table", cell: (s) => fmtBytes(s.blocks_table_bytes) },
            { header: "Embeddings table", cell: (s) => fmtBytes(s.block_embeddings_table_bytes) },
            { header: "Embeddings index", cell: (s) => fmtBytes(s.block_embeddings_index_bytes) },
            { header: "Peak RSS (MB)", cell: (s) => s.rss_mb_peak.toFixed(0) },
          ]}
        />
      </Section>
      <Section title="Query latency by corpus size" description="p50 / p95 in milliseconds.">
        <DataTable
          caption="Query latency by system and corpus size"
          rows={systems}
          rowKey={(s) => s}
          columns={[
            { header: "System", cell: (name) => name },
            ...sizes.map((s) => ({
              header: `${s.blocks.toLocaleString("en-US")} blocks`,
              cell: (name: string) => {
                const l = s.latency[name];
                return l ? `${fmtMs(l.p50_ms)} / ${fmtMs(l.p95_ms)}` : "–";
              },
            })),
          ]}
        />
      </Section>
    </>
  );
}

export function TrainingSection({ training }: { training: TrainingSummary }) {
  const rows: [string, string][] = [
    ["Status", training.ran ? training.status : `not run (${training.status})`],
    ["Base model", training.base_model],
    ["Artifact version", training.artifact_version ?? "–"],
    ["Training examples", String(training.train_examples)],
    ["Epochs", String(training.epochs)],
    ["Duration (s)", training.seconds.toFixed(1)],
    ["Final loss", training.final_loss == null ? "–" : training.final_loss.toFixed(4)],
  ];
  return (
    <Section title="Fine-tuning run">
      <DataTable
        caption="Reranker fine-tuning summary"
        rows={rows}
        rowKey={([k]) => k}
        columns={[
          { header: "Setting", cell: ([k]) => k },
          { header: "Value", cell: ([, v]) => v, align: "left" },
        ]}
      />
    </Section>
  );
}
