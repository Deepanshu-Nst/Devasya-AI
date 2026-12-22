export function fmtMetric(value: number | undefined | null, digits = 3): string {
  return value === undefined || value === null ? "–" : value.toFixed(digits);
}

export function fmtMs(value: number | undefined | null): string {
  if (value === undefined || value === null) return "–";
  return value >= 100 ? value.toFixed(0) : value.toFixed(1);
}

export function fmtSigned(value: number, digits = 3): string {
  return `${value >= 0 ? "+" : "−"}${Math.abs(value).toFixed(digits)}`;
}

export function fmtBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KiB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MiB`;
}

export const KIND_LABEL: Record<string, string> = {
  retrieval: "Retrieval",
  embedding: "Embedding models",
  reranker: "Rerankers",
  benchmark: "Benchmark",
  reranker_training: "Reranker training",
  answers: "Answers",
};

/** Query types across all modes, in first-seen order. */
export function queryTypes(modes: readonly { by_type: Record<string, unknown> }[]): string[] {
  const seen: string[] = [];
  for (const mode of modes) {
    for (const type of Object.keys(mode.by_type)) if (!seen.includes(type)) seen.push(type);
  }
  return seen.sort();
}
