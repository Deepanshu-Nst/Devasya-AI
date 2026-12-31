"use client";

import { FilePlus, FileText } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";

import { Button } from "@devasya/ui/components/button";
import { EmptyState } from "@devasya/ui/components/empty-state";
import { Spinner } from "@devasya/ui/components/spinner";

import { PageHeader } from "@/components/page-header";

import { canEditRole, useWorkspaceScope } from "../workspace/use-workspace";
import { useWorkspaceState } from "../workspace/workspace-provider";
import { useCreatePage, usePageChildren } from "./use-pages";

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
      <FilePlus aria-hidden="true" />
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
        description={
          canEdit ? (
            <>
              Or tell Devasya to save something from{" "}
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
      <ul
        aria-label="Top-level pages"
        className="bg-surface flex flex-col divide-y overflow-hidden rounded-xl border shadow-xs"
      >
        {root.data.map((page) => (
          <li key={page.id}>
            <Link
              href={`/pages/${page.id}`}
              className="hover:bg-surface-muted focus-visible:ring-ring flex items-center gap-3 px-4 py-3 text-sm transition-colors outline-none focus-visible:ring-2 focus-visible:ring-inset"
            >
              <span aria-hidden="true" className="flex size-5 items-center justify-center">
                {page.icon ?? <FileText className="text-muted-foreground size-4" />}
              </span>
              <span className="truncate font-medium">
                {page.title.trim() === "" ? "Untitled" : page.title}
              </span>
            </Link>
          </li>
        ))}
      </ul>
    );
  }

  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-6">
      <PageHeader title="Pages" description="Your notes and documents.">
        {root.data && root.data.length > 0 && canEdit ? (
          <Button onClick={createRoot} disabled={create.isPending}>
            <FilePlus aria-hidden="true" />
            New page
          </Button>
        ) : null}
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
