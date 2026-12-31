"use client";

import { AlertTriangle, ExternalLink } from "lucide-react";
import type { Route } from "next";
import Link from "next/link";
import { useRef, useState } from "react";

import { Badge } from "@devasya/ui/components/badge";
import { Button } from "@devasya/ui/components/button";
import { SuccessCheck } from "@devasya/ui/components/success-check";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@devasya/ui/components/dialog";
import { Spinner } from "@devasya/ui/components/spinner";

import type { ChangesetDetail } from "@/lib/api/changesets-schemas";

import { DiffView } from "./diff-view";
import { describeOperation, externalArguments } from "./operations";
import {
  CHANGESET_STATUS_META,
  canApprove,
  canReject,
  canUndo,
  changesetErrorMessage,
  eventLabel,
  explainConflict,
  isDestructive,
  operationLabel,
  updatedPageId,
} from "./status";
import { useChangeset, useDecideChangeset, type Decision } from "./use-changesets";

const CONFIRM_COPY: Record<Decision, { title: string; body: string; action: string }> = {
  approve: {
    title: "Apply this change?",
    body: "This change removes or archives content. Applying it edits the live page for everyone. You can undo it afterwards if nothing else touched those blocks.",
    action: "Apply change",
  },
  reject: {
    title: "Reject this proposal?",
    body: "The page stays as it is. The proposal is closed and cannot be applied later.",
    action: "Reject",
  },
  undo: {
    title: "Undo this change?",
    body: "The previous content is restored. If anyone edited the same blocks since, nothing is changed and you are told why. Edits elsewhere on the page are kept.",
    action: "Undo change",
  },
};

const DONE_MESSAGES: Record<Decision, string> = {
  approve: "Decision recorded.",
  reject: "Proposal rejected. The page was not changed.",
  undo: "Change undone.",
};

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section aria-label={title} className="flex flex-col gap-2">
      <h3 className="text-sm font-medium">{title}</h3>
      {children}
    </section>
  );
}

function formatTime(iso: string): string {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleString();
}

export function ChangesetReview({
  changesetId,
  headingLevel = 2,
}: {
  changesetId: string;
  headingLevel?: 2 | 3;
}) {
  const query = useChangeset(changesetId);
  const decide = useDecideChangeset(changesetId);
  const [confirm, setConfirm] = useState<Decision | null>(null);
  const [outcome, setOutcome] = useState<{
    tone: "ok" | "error";
    text: string;
    /** The change was applied: shown with a small check. */
    applied?: boolean;
  } | null>(null);
  const triggerRef = useRef<HTMLElement | null>(null);

  if (query.isPending) {
    return (
      <p className="text-muted-foreground flex items-center gap-2 text-sm">
        <Spinner label="Loading change" /> Loading change…
      </p>
    );
  }
  if (query.isError) {
    return (
      <div role="alert" className="flex flex-col items-start gap-2 text-sm">
        <p className="text-destructive">{changesetErrorMessage(query.error)}</p>
        <Button variant="outline" size="sm" onClick={() => void query.refetch()}>
          Retry
        </Button>
      </div>
    );
  }

  const detail: ChangesetDetail = query.data;
  const meta = CHANGESET_STATUS_META[detail.status];
  const busy = decide.isPending;
  const Heading = headingLevel === 2 ? "h2" : "h3";
  const pageId = updatedPageId(detail);
  const conflictLines =
    detail.status === "conflicted" || detail.conflict ? explainConflict(detail.conflict) : [];

  function run(decision: Decision) {
    setOutcome(null);
    decide.mutate(decision, {
      onSuccess: (result) =>
        setOutcome({
          tone: "ok",
          applied: decision === "approve" && result.status === "applied",
          text:
            decision === "approve"
              ? result.status === "applied"
                ? "Change applied to the page."
                : result.status === "conflicted"
                  ? "The page changed since this was proposed, so nothing was applied."
                  : result.status === "failed"
                    ? "The change could not be applied."
                    : DONE_MESSAGES.approve
              : DONE_MESSAGES[decision],
        }),
      onError: (error) => setOutcome({ tone: "error", text: changesetErrorMessage(error) }),
      onSettled: () => setConfirm(null),
    });
  }

  function request(decision: Decision, target: HTMLElement | null) {
    triggerRef.current = target;
    if (decision === "approve" && !isDestructive(detail)) run("approve");
    else setConfirm(decision);
  }

  return (
    <article
      aria-label={`Change: ${detail.summary}`}
      data-testid="changeset-review"
      data-changeset-status={detail.status}
      className="bg-surface flex flex-col gap-4 rounded-lg border p-4"
    >
      <header className="flex flex-col gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <Badge variant={meta.tone} data-testid="changeset-status">
            {meta.label}
          </Badge>
          <Badge variant="outline">{operationLabel(detail.operation_type)}</Badge>
        </div>
        <Heading className="text-base font-semibold">{detail.summary || "Proposed change"}</Heading>
        <p className="text-muted-foreground text-sm">
          Target page:{" "}
          {detail.page_id ? (
            <Link
              href={`/pages/${detail.page_id}` as Route}
              className="text-accent underline-offset-2 hover:underline"
            >
              {detail.page_title || detail.preview.page_title || "Untitled"}
            </Link>
          ) : (
            <span>{detail.preview.page_title || "a new page"}</span>
          )}
        </p>
      </header>

      {detail.status === "failed" ? (
        <p role="alert" className="text-destructive flex items-start gap-2 text-sm">
          <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
          {detail.error_code === "document_service_unavailable"
            ? "The document service was unavailable. You can try applying again."
            : `Applying failed${detail.error_code ? ` (${detail.error_code})` : ""}. You can try again.`}
        </p>
      ) : null}

      {conflictLines.length > 0 ? (
        <section
          aria-label="Conflict"
          data-testid="changeset-conflict"
          className="border-destructive/50 bg-destructive/10 flex flex-col gap-1 rounded-md border p-3 text-sm"
        >
          <h3 className="font-medium">Why this was not applied</h3>
          <ul className="list-disc pl-5">
            {conflictLines.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
          <p className="text-muted-foreground text-xs">
            Nothing on the page was changed. Ask Devasya to propose the change again.
          </p>
        </section>
      ) : null}

      <DiffView preview={detail.preview} />

      <Section title="Operations">
        <ol className="flex flex-col gap-1 text-sm" data-testid="changeset-operations">
          {detail.operations.map((op, index) => {
            const args = externalArguments(op);
            return (
              <li key={index} className="text-muted-foreground">
                {index + 1}. {describeOperation(op)}
                {args ? <code className="bg-muted ml-2 rounded px-1 text-xs">{args}</code> : null}
              </li>
            );
          })}
        </ol>
      </Section>

      <Section title="History">
        {detail.events.length === 0 ? (
          <p className="text-muted-foreground text-sm">No history yet.</p>
        ) : (
          <ol className="flex flex-col gap-1 text-sm" data-testid="changeset-history">
            {detail.events.map((event, index) => (
              <li key={index} className="flex flex-wrap gap-x-2">
                <span className="font-medium">{eventLabel(event.event)}</span>
                <time className="text-muted-foreground" dateTime={event.created_at}>
                  {formatTime(event.created_at)}
                </time>
              </li>
            ))}
          </ol>
        )}
      </Section>

      <div className="flex flex-wrap items-center gap-2">
        {canApprove(detail) ? (
          <Button
            variant="brand"
            disabled={busy}
            onClick={(event) => request("approve", event.currentTarget)}
            data-testid="changeset-approve"
          >
            {busy && decide.variables === "approve"
              ? "Applying…"
              : detail.status === "failed"
                ? "Try again"
                : "Approve"}
          </Button>
        ) : null}
        {canReject(detail) ? (
          <Button
            variant="outline"
            disabled={busy}
            onClick={(event) => request("reject", event.currentTarget)}
            data-testid="changeset-reject"
          >
            Reject
          </Button>
        ) : null}
        {canUndo(detail) ? (
          <Button
            variant="outline"
            disabled={busy}
            onClick={(event) => request("undo", event.currentTarget)}
            data-testid="changeset-undo"
          >
            Undo
          </Button>
        ) : null}
        {pageId ? (
          <Button asChild variant="link" size="sm">
            <Link href={`/pages/${pageId}` as Route} data-testid="changeset-open-page">
              Open updated page <ExternalLink aria-hidden="true" />
            </Link>
          </Button>
        ) : null}
        {detail.reverted_by_changeset_id ? (
          <Button asChild variant="link" size="sm">
            <Link href={`/delegate/changesets/${detail.reverted_by_changeset_id}` as Route}>
              View the undo
            </Link>
          </Button>
        ) : null}
      </div>

      <p
        role={outcome?.tone === "error" ? "alert" : "status"}
        aria-live="polite"
        data-testid="changeset-outcome"
        className={
          outcome?.tone === "error"
            ? "text-destructive text-sm"
            : "text-muted-foreground flex items-center gap-2 text-sm"
        }
      >
        {outcome?.applied ? <SuccessCheck /> : null}
        {outcome?.text ?? ""}
      </p>

      <Dialog
        open={confirm !== null}
        onOpenChange={(open) => (open || busy ? undefined : setConfirm(null))}
      >
        <DialogContent
          showCloseButton={false}
          onCloseAutoFocus={(event) => {
            // Return focus to the button that opened the dialog, even though it may re-render.
            if (triggerRef.current?.isConnected) {
              event.preventDefault();
              triggerRef.current.focus();
            }
          }}
        >
          <DialogHeader>
            <DialogTitle>{confirm ? CONFIRM_COPY[confirm].title : ""}</DialogTitle>
            <DialogDescription>{confirm ? CONFIRM_COPY[confirm].body : ""}</DialogDescription>
          </DialogHeader>
          <div className="flex justify-end gap-2">
            <Button variant="outline" disabled={busy} onClick={() => setConfirm(null)}>
              Cancel
            </Button>
            <Button
              disabled={busy || confirm === null}
              data-testid="changeset-confirm"
              onClick={() => confirm && run(confirm)}
            >
              {busy ? "Working…" : confirm ? CONFIRM_COPY[confirm].action : ""}
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </article>
  );
}
