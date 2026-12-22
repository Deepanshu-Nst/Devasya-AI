"use client";

import { FileUp, Inbox, NotebookPen } from "lucide-react";
import Link from "next/link";

import { Button } from "@devasya/ui/components/button";
import { EmptyState } from "@devasya/ui/components/empty-state";
import { Spinner } from "@devasya/ui/components/spinner";

import { PageHeader } from "@/components/page-header";
import type { RecentPage } from "@/lib/api/schemas";
import { absoluteTime, relativeTime } from "@/lib/relative-time";

import { useRecentPages } from "../pages/use-recent-pages";
import { CaptureForm } from "./capture-form";

function newestFirst(a: RecentPage, b: RecentPage): number {
  return new Date(b.created_at).getTime() - new Date(a.created_at).getTime();
}

function CapturedList() {
  const captures = useRecentPages("capture");
  const imports = useRecentPages("import");

  if (captures.isPending || imports.isPending) {
    return (
      <p className="text-muted-foreground flex items-center gap-2 text-sm">
        <Spinner label="Loading captures" /> Loading…
      </p>
    );
  }
  if (captures.isError || imports.isError) {
    return (
      <div role="alert" className="flex flex-col items-start gap-2 text-sm">
        <p className="text-destructive">Could not load your captures.</p>
        <Button
          variant="outline"
          size="sm"
          onClick={() => {
            void captures.refetch();
            void imports.refetch();
          }}
        >
          Retry
        </Button>
      </div>
    );
  }
  const items = [...captures.data, ...imports.data].sort(newestFirst);
  if (items.length === 0) {
    return (
      <EmptyState
        icon={Inbox}
        headingAs="h3"
        title="Nothing captured yet"
        description="Notes you save and files you import here become pages. They show up in this list."
      />
    );
  }
  return (
    <ul aria-label="Captured pages" className="bg-surface flex flex-col divide-y rounded-lg border">
      {items.map((page) => (
        <li key={page.id}>
          <Link
            href={`/pages/${page.id}`}
            className="hover:bg-muted flex items-center gap-3 px-4 py-3 text-sm"
          >
            {page.origin === "import" ? (
              <FileUp className="text-muted-foreground size-4 shrink-0" aria-hidden="true" />
            ) : (
              <NotebookPen className="text-muted-foreground size-4 shrink-0" aria-hidden="true" />
            )}
            <span className="flex-1 truncate font-medium">
              {page.title.trim() === "" ? "Untitled" : page.title}
            </span>
            <span className="text-muted-foreground text-xs">
              {page.origin === "import" ? "Imported" : "Captured"}{" "}
              <time dateTime={page.created_at} title={absoluteTime(page.created_at)}>
                {relativeTime(page.created_at)}
              </time>
            </span>
          </Link>
        </li>
      ))}
    </ul>
  );
}

export function InboxView() {
  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-8">
      <PageHeader
        title="Capture"
        description="Quick notes and imported files become pages you can search, ask about and organise."
      />
      <CaptureForm />
      <section aria-labelledby="captured-heading" className="flex flex-col gap-3">
        <h2 id="captured-heading" className="text-sm font-medium">
          Captured and imported
        </h2>
        <CapturedList />
      </section>
    </div>
  );
}
