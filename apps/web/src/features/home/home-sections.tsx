"use client";

import { CheckCircle2, FilePlus, FileText, FileUp, Inbox, NotebookPen } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import type { ReactNode } from "react";

import { Button } from "@devasya/ui/components/button";
import { Spinner } from "@devasya/ui/components/spinner";

import type { AgentRun } from "@/lib/api/agents-schemas";
import type { ChangesetSummary } from "@/lib/api/changesets-schemas";
import type { RecentPage } from "@/lib/api/schemas";
import { absoluteTime, relativeTime } from "@/lib/relative-time";

import { RunStatusBadge } from "../delegate/run-status-badge";
import { useCreatePage } from "../pages/use-pages";

export function HomeSection({
  id,
  title,
  action,
  children,
}: {
  id: string;
  title: string;
  action?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section aria-labelledby={id} className="flex min-w-0 flex-col gap-3">
      <div className="flex items-center justify-between gap-2">
        <h2 id={id} className="text-sm font-medium">
          {title}
        </h2>
        {action}
      </div>
      {children}
    </section>
  );
}

export function SectionLoading({ label }: { label: string }) {
  return (
    <p className="text-muted-foreground flex items-center gap-2 text-sm">
      <Spinner label={label} /> Loading…
    </p>
  );
}

export function SectionError({ what, onRetry }: { what: string; onRetry: () => void }) {
  return (
    <div role="alert" className="flex flex-col items-start gap-2 text-sm">
      <p className="text-destructive">Could not load {what}.</p>
      <Button variant="outline" size="sm" onClick={onRetry}>
        Retry
      </Button>
    </div>
  );
}

function Quiet({ children }: { children: ReactNode }) {
  return (
    <div className="bg-surface text-muted-foreground flex flex-col items-start gap-3 rounded-lg border border-dashed p-4 text-sm">
      {children}
    </div>
  );
}

function When({ iso }: { iso: string }) {
  return (
    <time
      dateTime={iso}
      title={absoluteTime(iso)}
      className="text-muted-foreground shrink-0 text-xs"
    >
      {relativeTime(iso)}
    </time>
  );
}

const pageTitle = (title: string) => (title.trim() === "" ? "Untitled" : title);

export function PendingReviewList({
  items,
  hasMore,
}: {
  items: readonly ChangesetSummary[];
  hasMore: boolean;
}) {
  if (items.length === 0) {
    return (
      <Quiet>
        <span className="flex items-center gap-2">
          <CheckCircle2 className="size-4" aria-hidden="true" />
          Nothing waiting for review
        </span>
      </Quiet>
    );
  }
  return (
    <>
      <ul
        aria-label="Needs your review"
        className="bg-surface flex flex-col divide-y rounded-lg border"
      >
        {items.map((changeset) => (
          <li key={changeset.id}>
            <Link
              href={`/delegate/changesets/${changeset.id}`}
              className="hover:bg-muted flex flex-col gap-0.5 px-4 py-3 text-sm"
            >
              <span className="flex items-start justify-between gap-2">
                <span className="truncate font-medium">
                  {changeset.summary.trim() || "Proposed change"}
                </span>
                <When iso={changeset.created_at} />
              </span>
              <span className="text-muted-foreground truncate text-xs">
                {pageTitle(changeset.page_title ?? "")}
              </span>
            </Link>
          </li>
        ))}
      </ul>
      {hasMore ? (
        <Link href="/review" className="text-accent text-sm underline-offset-4 hover:underline">
          See everything waiting for review
        </Link>
      ) : null}
    </>
  );
}

export function RecentPagesList({
  pages,
  canEdit,
}: {
  pages: readonly RecentPage[];
  canEdit: boolean;
}) {
  const router = useRouter();
  const createPage = useCreatePage();
  if (pages.length === 0) {
    return (
      <Quiet>
        <span>No pages yet. Pages you create or capture show up here.</span>
        {canEdit ? (
          <span className="flex flex-wrap gap-2">
            <Button
              size="sm"
              variant="outline"
              disabled={createPage.isPending}
              onClick={() =>
                createPage.mutate(
                  { parentId: null },
                  { onSuccess: (page) => router.push(`/pages/${page.id}`) },
                )
              }
            >
              <FilePlus aria-hidden="true" />
              Create page
            </Button>
            <Button asChild size="sm" variant="outline">
              <Link href="/inbox">
                <Inbox aria-hidden="true" />
                Capture
              </Link>
            </Button>
          </span>
        ) : null}
        {createPage.isError ? (
          <span role="alert" className="text-destructive">
            Could not create the page.
          </span>
        ) : null}
      </Quiet>
    );
  }
  return (
    <ul aria-label="Recent pages" className="bg-surface flex flex-col divide-y rounded-lg border">
      {pages.map((page) => (
        <li key={page.id}>
          <Link
            href={`/pages/${page.id}`}
            className="hover:bg-muted flex items-center gap-3 px-4 py-2.5 text-sm"
          >
            <span aria-hidden="true" className="flex size-5 shrink-0 items-center justify-center">
              {page.icon ?? <FileText className="text-muted-foreground size-4" />}
            </span>
            <span className="flex-1 truncate font-medium">{pageTitle(page.title)}</span>
            <When iso={page.updated_at} />
          </Link>
        </li>
      ))}
    </ul>
  );
}

export type ActivityItem =
  | { kind: "run"; id: string; at: string; run: AgentRun }
  | { kind: "capture"; id: string; at: string; page: RecentPage };

/** Agent runs and captured/imported pages, newest first. */
export function mergeActivity(
  runs: readonly AgentRun[],
  pages: readonly RecentPage[],
  max = 8,
): ActivityItem[] {
  const items: ActivityItem[] = [
    ...runs.map((run) => ({ kind: "run" as const, id: `run-${run.id}`, at: run.created_at, run })),
    ...pages
      .filter((page) => page.origin === "capture" || page.origin === "import")
      .map((page) => ({
        kind: "capture" as const,
        id: `page-${page.id}`,
        at: page.created_at,
        page,
      })),
  ];
  const time = (iso: string) => {
    const value = new Date(iso).getTime();
    return Number.isNaN(value) ? 0 : value;
  };
  return items.sort((a, b) => time(b.at) - time(a.at)).slice(0, max);
}

export function ActivityList({ items }: { items: readonly ActivityItem[] }) {
  if (items.length === 0) {
    return (
      <Quiet>
        <span>No activity yet. Captures and agent tasks show up here.</span>
      </Quiet>
    );
  }
  return (
    <ul
      aria-label="Recent activity"
      className="bg-surface flex flex-col divide-y rounded-lg border"
    >
      {items.map((item) =>
        item.kind === "run" ? (
          <li key={item.id}>
            <Link
              href={`/delegate/runs/${item.run.id}`}
              className="hover:bg-muted flex items-center gap-3 px-4 py-2.5 text-sm"
            >
              <span className="flex-1 truncate">{item.run.request}</span>
              <RunStatusBadge status={item.run.status} />
              <When iso={item.at} />
            </Link>
          </li>
        ) : (
          <li key={item.id}>
            <Link
              href={`/pages/${item.page.id}`}
              className="hover:bg-muted flex items-center gap-3 px-4 py-2.5 text-sm"
            >
              {item.page.origin === "import" ? (
                <FileUp className="text-muted-foreground size-4 shrink-0" aria-hidden="true" />
              ) : (
                <NotebookPen className="text-muted-foreground size-4 shrink-0" aria-hidden="true" />
              )}
              <span className="flex-1 truncate">
                {item.page.origin === "import" ? "Imported" : "Captured"}{" "}
                <span className="font-medium">{pageTitle(item.page.title)}</span>
              </span>
              <When iso={item.at} />
            </Link>
          </li>
        ),
      )}
    </ul>
  );
}
