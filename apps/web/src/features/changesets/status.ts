import type {
  ChangesetDetail,
  ChangesetStatus,
  ChangesetSummary,
} from "@/lib/api/changesets-schemas";
import { isApiError } from "@/lib/api/errors";

type Tone = "default" | "secondary" | "outline" | "accent" | "success" | "destructive";

export const CHANGESET_STATUS_META: Record<ChangesetStatus, { label: string; tone: Tone }> = {
  draft: { label: "Draft", tone: "outline" },
  awaiting_approval: { label: "Awaiting approval", tone: "accent" },
  approved: { label: "Applying", tone: "secondary" },
  rejected: { label: "Rejected", tone: "outline" },
  applied: { label: "Applied", tone: "success" },
  failed: { label: "Failed", tone: "destructive" },
  reverted: { label: "Reverted", tone: "outline" },
  conflicted: { label: "Conflict", tone: "destructive" },
};

export const OPERATION_LABELS: Record<string, string> = {
  create_page: "Create page",
  edit_page: "Edit page",
  rename_page: "Rename page",
  move_page: "Move page",
  archive_page: "Archive page",
  external_tool_call: "External tool call",
  revert: "Undo of an earlier change",
};

export function operationLabel(type: string): string {
  return OPERATION_LABELS[type] ?? type;
}

type Decidable = Pick<ChangesetSummary, "status" | "operation_type">;

/** Awaiting approval, or a failed apply that the contract allows to retry. */
export function canApprove(changeset: Decidable): boolean {
  return changeset.status === "awaiting_approval" || changeset.status === "failed";
}

export function canReject(changeset: Decidable): boolean {
  return changeset.status === "awaiting_approval";
}

/** Only applied changes can be undone, and an undo itself cannot. */
export function canUndo(changeset: Decidable & Pick<ChangesetSummary, "reverted_by_changeset_id">) {
  return (
    changeset.status === "applied" &&
    changeset.operation_type !== "revert" &&
    changeset.reverted_by_changeset_id === null
  );
}

export function isPending(status: ChangesetStatus): boolean {
  return status === "awaiting_approval" || status === "approved";
}

/** Approving this removes content, so the UI asks first. */
export function isDestructive(detail: ChangesetDetail): boolean {
  return (
    detail.operation_type === "archive_page" ||
    detail.preview.diff.some((entry) => entry.kind === "removed")
  );
}

/** The page worth linking after the change was applied (the created page for create_page). */
export function updatedPageId(detail: Pick<ChangesetDetail, "page_id" | "status">): string | null {
  return detail.status === "applied" || detail.status === "reverted" ? detail.page_id : null;
}

const EVENT_LABELS: Record<string, string> = {
  created: "Proposed",
  proposed: "Proposed",
  approved: "Approved",
  rejected: "Rejected",
  applied: "Applied",
  apply_started: "Applying",
  apply_failed: "Apply failed",
  failed: "Apply failed",
  conflicted: "Conflict detected",
  reverted: "Reverted",
  undo_requested: "Undo requested",
  undo_conflict: "Undo conflicted",
  reverts: "Undo of an earlier change",
};

export function eventLabel(event: string): string {
  return EVENT_LABELS[event] ?? event.replaceAll("_", " ");
}

const CONFLICT_REASONS: Record<string, string> = {
  missing: "a block this change edits no longer exists",
  changed: "a block this change edits was modified after it was proposed",
  anchor_missing: "the block it should be inserted next to no longer exists",
  duplicate_id: "a block with the same id already exists",
  invalid: "the change is no longer valid for the current page",
};

/** Sentences explaining a conflict from the server's `conflict` payload. */
export function explainConflict(conflict: Record<string, unknown> | null): string[] {
  if (!conflict) return [];
  const raw = conflict.conflicts;
  const lines: string[] = [];
  if (Array.isArray(raw)) {
    for (const item of raw) {
      if (typeof item !== "object" || item === null) continue;
      const reason = (item as Record<string, unknown>).reason;
      const key = typeof reason === "string" ? reason : "invalid";
      lines.push(
        `Operation ${Number((item as Record<string, unknown>).index ?? 0) + 1}: ${CONFLICT_REASONS[key] ?? key}.`,
      );
    }
  }
  if (lines.length === 0) {
    lines.push("The page changed since this was proposed, so it could not be applied safely.");
  }
  return lines;
}

/** Friendly copy for failed decisions. Never includes server detail. */
export function changesetErrorMessage(error: unknown): string {
  if (isApiError(error)) {
    if (error.code === "undo_conflict") {
      return "Undo would overwrite later edits to the same blocks, so nothing was changed.";
    }
    if (error.code === "invalid_state") {
      return "This change was already decided. The view was refreshed.";
    }
    if (error.code === "document_service_unavailable") {
      return "The document service is unavailable. The change stays approved; try again shortly.";
    }
    switch (error.kind) {
      case "forbidden":
        return "Only editors and owners can decide on changes.";
      case "not-found":
        return "This change no longer exists.";
      case "conflict":
        return "This change can no longer be applied in its current state.";
      case "network":
        return "Can't reach Devasya. Check your connection and try again.";
      default:
        break;
    }
  }
  return "Something went wrong. Please try again.";
}
