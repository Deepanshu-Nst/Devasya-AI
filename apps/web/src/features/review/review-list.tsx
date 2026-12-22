"use client";

import { FileText, Mic, Plug, Sparkles, User, type LucideIcon } from "lucide-react";
import Link from "next/link";

import { Badge } from "@devasya/ui/components/badge";

import type { ChangesetStatus, ChangesetSummary } from "@/lib/api/changesets-schemas";
import { absoluteTime, relativeTime } from "@/lib/relative-time";

export const DECIDED_STATUSES: readonly ChangesetStatus[] = [
  "applied",
  "rejected",
  "reverted",
  "failed",
];

const STATUS_LABELS: Record<ChangesetStatus, string> = {
  draft: "Draft",
  awaiting_approval: "Waiting for review",
  approved: "Approved",
  rejected: "Rejected",
  applied: "Applied",
  failed: "Failed",
  reverted: "Undone",
  conflicted: "Conflict",
};

const STATUS_VARIANTS: Record<
  ChangesetStatus,
  "default" | "secondary" | "outline" | "accent" | "success" | "destructive"
> = {
  draft: "outline",
  awaiting_approval: "accent",
  approved: "secondary",
  rejected: "outline",
  applied: "success",
  failed: "destructive",
  reverted: "outline",
  conflicted: "destructive",
};

/** Who proposed the change: Devasya (from a task or by voice), a connected app, or the user (undo). */
export function originLabel(origin: string): { label: string; icon: LucideIcon } {
  const value = origin.toLowerCase();
  if (value.includes("mcp")) return { label: "Connected app", icon: Plug };
  if (value === "voice") return { label: "Devasya (voice)", icon: Mic };
  if (value === "user") return { label: "You", icon: User };
  return { label: "Devasya", icon: Sparkles };
}

export function ReviewRow({
  changeset,
  showStatus = false,
}: {
  changeset: ChangesetSummary;
  showStatus?: boolean;
}) {
  const origin = originLabel(changeset.origin);
  const OriginIcon = origin.icon;
  const pageTitle = changeset.page_title?.trim() || "Untitled";
  return (
    <li className="flex flex-col gap-1.5 px-4 py-3" data-testid="review-row">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <Link
          href={`/delegate/changesets/${changeset.id}`}
          className="font-medium underline-offset-4 hover:underline"
        >
          {changeset.summary.trim() || "Proposed change"}
        </Link>
        {showStatus ? (
          <Badge variant={STATUS_VARIANTS[changeset.status]}>
            {STATUS_LABELS[changeset.status]}
          </Badge>
        ) : null}
      </div>
      <div className="text-muted-foreground flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
        {changeset.page_id ? (
          <Link
            href={`/pages/${changeset.page_id}`}
            className="hover:text-foreground inline-flex items-center gap-1 underline-offset-4 hover:underline"
          >
            <FileText className="size-3.5" aria-hidden="true" />
            {pageTitle}
          </Link>
        ) : changeset.page_title ? (
          <span className="inline-flex items-center gap-1">
            <FileText className="size-3.5" aria-hidden="true" />
            {pageTitle}
          </span>
        ) : null}
        <span className="inline-flex items-center gap-1">
          <OriginIcon className="size-3.5" aria-hidden="true" />
          {origin.label}
        </span>
        <time dateTime={changeset.created_at} title={absoluteTime(changeset.created_at)}>
          {relativeTime(changeset.created_at)}
        </time>
      </div>
    </li>
  );
}

export function ReviewList({
  items,
  label,
  showStatus = false,
}: {
  items: readonly ChangesetSummary[];
  label: string;
  showStatus?: boolean;
}) {
  return (
    <ul aria-label={label} className="bg-surface flex flex-col divide-y rounded-lg border">
      {items.map((changeset) => (
        <ReviewRow key={changeset.id} changeset={changeset} showStatus={showStatus} />
      ))}
    </ul>
  );
}
