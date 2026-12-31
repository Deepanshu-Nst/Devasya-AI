"use client";

import { useState } from "react";

import type { BlockView, ChangesetPreview, DiffEntry } from "@/lib/api/changesets-schemas";
import { cn } from "@devasya/ui/lib/utils";

import {
  blockLabel,
  describeStats,
  DIFF_KIND_LABELS,
  diffStats,
  visibleEntries,
  wordDiff,
} from "./diff";

const KIND_STYLES: Record<DiffEntry["kind"], string> = {
  added: "border-l-success bg-success/8",
  removed: "border-l-destructive bg-destructive/6",
  changed: "border-l-warning bg-warning/10",
  unchanged: "border-l-border-strong bg-surface-muted",
};

const INS_CLASS = "bg-success/18 rounded-xs no-underline";
const DEL_CLASS = "bg-destructive/12 decoration-destructive/50 rounded-xs";

function BlockText({ block }: { block: BlockView }) {
  return (
    <p
      className={cn(
        "text-sm break-words whitespace-pre-wrap",
        block.type === "heading" && "font-semibold",
        block.type === "codeBlock" && "font-mono text-xs",
      )}
      style={{ paddingInlineStart: `${Math.min(block.depth, 3) * 16}px` }}
    >
      {block.text || <span className="text-muted-foreground italic">(empty)</span>}
    </p>
  );
}

function ChangedText({ before, after }: { before: BlockView; after: BlockView }) {
  const parts = wordDiff(before.text, after.text);
  return (
    <p className="text-sm break-words whitespace-pre-wrap" data-testid="diff-inline">
      {parts.map((part, index) =>
        part.kind === "added" ? (
          <ins key={index} className={INS_CLASS}>
            {part.text}
          </ins>
        ) : part.kind === "removed" ? (
          <del key={index} className={DEL_CLASS}>
            {part.text}
          </del>
        ) : (
          <span key={index}>{part.text}</span>
        ),
      )}
    </p>
  );
}

function Entry({ entry }: { entry: DiffEntry }) {
  const block = entry.after ?? entry.before;
  return (
    <li
      data-testid="diff-entry"
      data-diff-kind={entry.kind}
      className={cn(
        "flex flex-col gap-1 rounded-l-xs rounded-r-lg border-l-2 py-2 pr-3 pl-3",
        KIND_STYLES[entry.kind],
      )}
    >
      <div className="text-muted-foreground flex items-center gap-2 text-xs font-medium">
        <span>{DIFF_KIND_LABELS[entry.kind]}</span>
        {block ? <span>· {blockLabel(block)}</span> : null}
      </div>
      {entry.kind === "changed" && entry.before && entry.after ? (
        <div className="grid gap-2 md:grid-cols-2">
          <div className="flex flex-col gap-0.5">
            <span className="text-muted-foreground text-2xs font-medium">Before</span>
            <p data-testid="diff-before" className="text-sm break-words whitespace-pre-wrap">
              {entry.before.text}
            </p>
          </div>
          <div className="flex flex-col gap-0.5">
            <span className="text-muted-foreground text-2xs font-medium">After</span>
            <p data-testid="diff-after" className="text-sm break-words whitespace-pre-wrap">
              {entry.after.text}
            </p>
          </div>
          <div className="md:col-span-2">
            <ChangedText before={entry.before} after={entry.after} />
          </div>
        </div>
      ) : block ? (
        <div data-testid={entry.kind === "removed" ? "diff-before" : "diff-after"}>
          <BlockText block={block} />
        </div>
      ) : null}
    </li>
  );
}

function parentLabel(ref: { id: string | null; title?: string | null | undefined }): string {
  if (!ref.id) return "top level";
  return ref.title ? `“${ref.title}”` : "another page";
}

/** Added / removed / changed blocks plus title and move changes, from the server preview. */
export function DiffView({ preview }: { preview: ChangesetPreview }) {
  const [showUnchanged, setShowUnchanged] = useState(false);
  const stats = diffStats(preview.diff);
  const entries = visibleEntries(preview.diff, showUnchanged);
  const nothing = entries.length === 0 && !preview.title_change && !preview.move;
  return (
    <section aria-label="Changes" className="flex flex-col gap-2" data-testid="diff-view">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-muted-foreground text-xs font-medium">Changes</h3>
        <p className="text-muted-foreground text-xs" data-testid="diff-stats">
          {describeStats(stats)}
        </p>
      </div>
      {preview.title_change ? (
        <p
          className="bg-surface-muted rounded-lg px-3 py-2 text-sm"
          data-testid="diff-title-change"
        >
          Title: <del className={DEL_CLASS}>{preview.title_change.from}</del>{" "}
          <ins className={INS_CLASS}>{preview.title_change.to}</ins>
        </p>
      ) : null}
      {preview.move ? (
        <p className="bg-surface-muted rounded-lg px-3 py-2 text-sm" data-testid="diff-move">
          Moves from {parentLabel(preview.move.from_parent)} to{" "}
          {parentLabel(preview.move.to_parent)}
        </p>
      ) : null}
      {entries.length > 0 ? (
        <ul className="flex flex-col gap-1.5">
          {entries.map((entry, index) => (
            <Entry
              key={`${entry.after?.block_id ?? entry.before?.block_id ?? "x"}-${index}`}
              entry={entry}
            />
          ))}
        </ul>
      ) : nothing ? (
        <p className="text-muted-foreground text-sm">There are no block changes to show.</p>
      ) : null}
      {preview.diff_truncated ? (
        <p className="text-muted-foreground text-xs">
          The preview is truncated; the change is larger.
        </p>
      ) : null}
      {stats.unchanged > 0 ? (
        <button
          type="button"
          onClick={() => setShowUnchanged((value) => !value)}
          aria-pressed={showUnchanged}
          className="text-accent focus-visible:ring-ring w-fit rounded text-xs underline-offset-4 outline-none hover:underline focus-visible:ring-2"
        >
          {showUnchanged ? "Hide" : "Show"} {stats.unchanged} unchanged{" "}
          {stats.unchanged === 1 ? "block" : "blocks"}
        </button>
      ) : null}
    </section>
  );
}
