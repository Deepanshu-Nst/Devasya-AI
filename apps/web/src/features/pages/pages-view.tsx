"use client";

import { ChevronRight, FileText, Plus } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";

import { Button } from "@devasya/ui/components/button";
import { EmptyState } from "@devasya/ui/components/empty-state";
import { Spinner } from "@devasya/ui/components/spinner";

import { PageHeader } from "@/components/page-header";
import type { PageNode, PageOrigin, RecentPage } from "@/lib/api/schemas";
import { absoluteTime, relativeTime } from "@/lib/relative-time";

import { canEditRole, useWorkspaceScope } from "../workspace/use-workspace";
import { useWorkspaceState } from "../workspace/workspace-provider";
import { useCreatePage, usePageChildren } from "./use-pages";
import { useRecentPages } from "./use-recent-pages";

const RECENT_LIMIT = 6;

const ORIGIN_LABEL: Record<PageOrigin, string> = {
  capture: "Saved from chat",
  import: "Imported",
  sample: "Sample",
};

function titleOf(title: string): string {
  return title.trim() === "" ? "Untitled" : title;
}

function PageIcon({ icon, size }: { icon: string | null; size: "sm" | "lg" }) {
  if (icon) {
    return (
      <span
        aria-hidden="true"
        className={
          size === "lg"
            ? "flex size-9 items-center justify-center text-[1.75rem] leading-none"
            : "flex size-5 items-center justify-center text-base leading-none"
        }
      >
        {icon}
      </span>
    );
  }
  return size === "lg" ? (
    <span
      aria-hidden="true"
      className="bg-surface-muted text-subtle-foreground flex size-9 items-center justify-center rounded-lg border"
    >
      <FileText className="size-[1.125rem]" strokeWidth={1.75} />
    </span>
  ) : (
    <span aria-hidden="true" className="flex size-5 items-center justify-center">
      <FileText className="text-subtle-foreground size-4" strokeWidth={1.75} />
    </span>
  );
}

function RecentCard({ page }: { page: RecentPage }) {
  return (
    <li>
      <Link
        href={`/pages/${page.id}`}
        className="group bg-surface hover:border-border-strong focus-visible:ring-ring flex h-full flex-col gap-4 rounded-xl border p-4 shadow-xs transition-[border-color,box-shadow,transform] duration-200 outline-none hover:-translate-y-px hover:shadow-sm focus-visible:ring-2 motion-reduce:transition-none motion-reduce:hover:translate-y-0"
      >
        <PageIcon icon={page.icon} size="lg" />
        <span className="line-clamp-2 text-sm leading-snug font-medium">{titleOf(page.title)}</span>
        <span className="text-muted-foreground mt-auto flex items-center gap-1.5 text-xs">
          <time dateTime={page.updated_at} title={absoluteTime(page.updated_at)}>
            Edited {relativeTime(page.updated_at)}
          </time>
          {page.origin ? (
            <>
              <span aria-hidden="true">·</span>
              <span>{ORIGIN_LABEL[page.origin]}</span>
            </>
          ) : null}
        </span>
      </Link>
    </li>
  );
}

/** Recently edited pages as cards; hidden when there are none or they cannot be loaded. */
function RecentPages() {
  const recent = useRecentPages(undefined, RECENT_LIMIT);
  if (recent.isError || (recent.isSuccess && recent.data.length === 0)) return null;
  return (
    <section aria-labelledby="pages-recent-heading" className="flex flex-col gap-3">
      <h2
        id="pages-recent-heading"
        className="text-muted-foreground text-xs font-medium tracking-wide uppercase"
      >
        Recently edited
      </h2>
      {recent.isPending ? (
        <div aria-hidden="true" className="grid grid-cols-2 gap-3 sm:grid-cols-3">
          {[0, 1, 2].map((i) => (
            <div
              key={i}
              className="bg-muted h-32 animate-pulse rounded-xl motion-reduce:animate-none"
            />
          ))}
        </div>
      ) : (
        <ul aria-label="Recent pages" className="grid grid-cols-2 gap-3 sm:grid-cols-3">
          {recent.data.slice(0, RECENT_LIMIT).map((page) => (
            <RecentCard key={page.id} page={page} />
          ))}
        </ul>
      )}
    </section>
  );
}

function AllPages({ pages }: { pages: PageNode[] }) {
  return (
    <section aria-labelledby="pages-all-heading" className="flex flex-col gap-3">
      <h2
        id="pages-all-heading"
        className="text-muted-foreground text-xs font-medium tracking-wide uppercase"
      >
        All pages
      </h2>
      <ul
        aria-label="Top-level pages"
        className="bg-surface flex flex-col overflow-hidden rounded-xl border p-1 shadow-xs"
      >
        {pages.map((page) => (
          <li key={page.id}>
            <Link
              href={`/pages/${page.id}`}
              className="hover:bg-muted focus-visible:ring-ring group flex h-10 items-center gap-2.5 rounded-lg px-3 text-sm transition-colors outline-none focus-visible:ring-2 focus-visible:ring-inset"
            >
              <PageIcon icon={page.icon} size="sm" />
              <span className="min-w-0 flex-1 truncate font-medium">{titleOf(page.title)}</span>
              <span
                aria-hidden="true"
                className="text-subtle-foreground flex shrink-0 items-center gap-2 text-xs"
              >
                <span className="hidden sm:inline">{relativeTime(page.updated_at)}</span>
                <ChevronRight className="size-3.5 opacity-0 transition-opacity group-hover:opacity-100" />
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}

export function PagesView() {
  const scope = useWorkspaceScope();
  const workspace = useWorkspaceState();
  const router = useRouter();
  const root = usePageChildren(null);
  const create = useCreatePage();
  const canEdit = scope !== null && canEditRole(scope.role);

  const createRoot = () =>
    create.mutate({ parentId: null }, { onSuccess: (page) => router.push(`/pages/${page.id}`) });

  const createButton = canEdit ? (
    <Button onClick={createRoot} disabled={create.isPending}>
      <Plus aria-hidden="true" />
      {create.isPending ? "Creating…" : "New page"}
    </Button>
  ) : null;

  let body;
  if (workspace.status === "error") {
    body = (
      <div role="alert" className="flex flex-col items-start gap-2 text-sm">
        <p className="text-destructive">Could not load your workspace.</p>
        <Button variant="outline" size="sm" onClick={workspace.retry}>
          Retry
        </Button>
      </div>
    );
  } else if (workspace.status === "loading" || root.isPending) {
    body = (
      <p className="text-muted-foreground flex items-center gap-2 text-sm">
        <Spinner label="Loading pages" /> Loading pages…
      </p>
    );
  } else if (root.isError) {
    body = (
      <div role="alert" className="flex flex-col items-start gap-2 text-sm">
        <p className="text-destructive">Could not load pages.</p>
        <Button variant="outline" size="sm" onClick={() => void root.refetch()}>
          Retry
        </Button>
      </div>
    );
  } else if (root.data.length === 0) {
    body = (
      <EmptyState
        icon={FileText}
        title="No pages yet"
        className="bg-surface-muted/60 border border-dashed"
        description={
          canEdit ? (
            <>
              Pages hold your notes, plans and docs. Start with a blank page, or tell Devasya to
              save something from{" "}
              <Link href="/ask" className="text-accent underline-offset-4 hover:underline">
                Home
              </Link>
              .
            </>
          ) : (
            "Nothing has been shared in this workspace yet."
          )
        }
        actions={createButton}
      />
    );
  } else {
    body = (
      <>
        <RecentPages />
        <AllPages pages={root.data} />
      </>
    );
  }

  return (
    <div className="mx-auto flex w-full max-w-4xl flex-col gap-8 pb-12 sm:pt-4">
      <PageHeader title="Pages" description="Your notes and documents.">
        {root.data && root.data.length > 0 && canEdit ? createButton : null}
      </PageHeader>
      {create.isError ? (
        <p role="alert" className="text-destructive text-sm">
          Could not create the page.
        </p>
      ) : null}
      {body}
    </div>
  );
}
