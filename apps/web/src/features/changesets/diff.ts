import type { BlockView, ChangesetDetail, DiffEntry } from "@/lib/api/changesets-schemas";

export interface DiffStats {
  added: number;
  removed: number;
  changed: number;
  unchanged: number;
}

export function diffStats(entries: readonly DiffEntry[]): DiffStats {
  const stats: DiffStats = { added: 0, removed: 0, changed: 0, unchanged: 0 };
  for (const entry of entries) stats[entry.kind] += 1;
  return stats;
}

/** Entries to render. Unchanged blocks are context and hidden unless asked for. */
export function visibleEntries(entries: readonly DiffEntry[], showUnchanged: boolean): DiffEntry[] {
  return showUnchanged ? [...entries] : entries.filter((entry) => entry.kind !== "unchanged");
}

export function hasVisibleChanges(detail: ChangesetDetail): boolean {
  const preview = detail.preview;
  return (
    preview.diff.some((entry) => entry.kind !== "unchanged") ||
    preview.title_change !== null ||
    preview.move !== null
  );
}

export interface WordPart {
  kind: "same" | "added" | "removed";
  text: string;
}

const MAX_TOKENS = 600;

/** Whitespace-preserving word diff (LCS). Falls back to one removed + one added part when large. */
export function wordDiff(before: string, after: string): WordPart[] {
  if (before === after) return before === "" ? [] : [{ kind: "same", text: before }];
  const a = before.match(/\s+|\S+/g) ?? [];
  const b = after.match(/\s+|\S+/g) ?? [];
  if (a.length > MAX_TOKENS || b.length > MAX_TOKENS) {
    return [
      ...(before ? [{ kind: "removed" as const, text: before }] : []),
      ...(after ? [{ kind: "added" as const, text: after }] : []),
    ];
  }
  const rows = a.length + 1;
  const cols = b.length + 1;
  const table = new Uint16Array(rows * cols);
  for (let i = a.length - 1; i >= 0; i -= 1) {
    for (let j = b.length - 1; j >= 0; j -= 1) {
      table[i * cols + j] =
        a[i] === b[j]
          ? table[(i + 1) * cols + j + 1]! + 1
          : Math.max(table[(i + 1) * cols + j]!, table[i * cols + j + 1]!);
    }
  }
  const parts: WordPart[] = [];
  const push = (kind: WordPart["kind"], text: string) => {
    const last = parts[parts.length - 1];
    if (last && last.kind === kind) last.text += text;
    else parts.push({ kind, text });
  };
  let i = 0;
  let j = 0;
  while (i < a.length && j < b.length) {
    if (a[i] === b[j]) {
      push("same", a[i]!);
      i += 1;
      j += 1;
    } else if (table[(i + 1) * cols + j]! >= table[i * cols + j + 1]!) {
      push("removed", a[i]!);
      i += 1;
    } else {
      push("added", b[j]!);
      j += 1;
    }
  }
  while (i < a.length) push("removed", a[i++]!);
  while (j < b.length) push("added", b[j++]!);
  return parts;
}

const BLOCK_LABELS: Record<string, string> = {
  paragraph: "Paragraph",
  heading: "Heading",
  bulletListItem: "Bullet",
  numberedListItem: "Numbered item",
  checkListItem: "Checklist item",
  quote: "Quote",
  codeBlock: "Code",
};

export function blockLabel(block: BlockView): string {
  const base = BLOCK_LABELS[block.type] ?? block.type;
  const level = block.props.level;
  if (block.type === "heading" && typeof level === "number") return `${base} ${level}`;
  return base;
}

export const DIFF_KIND_LABELS: Record<DiffEntry["kind"], string> = {
  added: "Added",
  removed: "Removed",
  changed: "Changed",
  unchanged: "Unchanged",
};

export function describeStats(stats: DiffStats): string {
  const parts: string[] = [];
  if (stats.added) parts.push(`${stats.added} added`);
  if (stats.changed) parts.push(`${stats.changed} changed`);
  if (stats.removed) parts.push(`${stats.removed} removed`);
  return parts.length > 0 ? parts.join(", ") : "No block changes";
}
