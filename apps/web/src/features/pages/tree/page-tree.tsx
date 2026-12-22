"use client";

import { useQueryClient } from "@tanstack/react-query";
import { FilePlus } from "lucide-react";
import { useRouter } from "next/navigation";
import { useCallback, useId, useMemo, useRef, useState } from "react";

import { Button } from "@devasya/ui/components/button";
import { Spinner } from "@devasya/ui/components/spinner";

import { isApiError } from "@/lib/api/errors";
import type { PageDetail, PageNode } from "@/lib/api/schemas";
import { queryKeys } from "@/lib/query-keys";

import { canEditRole, useWorkspaceScope } from "../../workspace/use-workspace";
import { useWorkspaceState } from "../../workspace/workspace-provider";
import {
  useArchivePage,
  useCreatePage,
  useMovePage,
  usePageChildren,
  useRenamePage,
} from "../use-pages";
import { ArchivePageDialog } from "./archive-dialog";
import { MovePageDialog } from "./move-dialog";
import { PageTreeProvider, type PageTreeController } from "./tree-context";
import { TreeLevel } from "./tree-level";

function describeError(error: unknown, fallback: string): string {
  if (isApiError(error, "forbidden")) return "You do not have permission to change pages.";
  if (isApiError(error, "conflict")) return "That change conflicts with the page hierarchy.";
  if (isApiError(error, "not-found")) return "That page no longer exists.";
  return fallback;
}

export interface PageTreeProps {
  /** Page currently open, highlighted in the tree. */
  activePageId: string | null;
  /** Called after navigation so the mobile sheet can close. */
  onNavigate?: () => void;
}

export function PageTree({ activePageId, onNavigate }: PageTreeProps) {
  const scope = useWorkspaceScope();
  const workspace = useWorkspaceState();
  const root = usePageChildren(null);
  const router = useRouter();
  const queryClient = useQueryClient();
  const idPrefix = useId();
  const treeRef = useRef<HTMLUListElement | null>(null);

  const [expanded, setExpanded] = useState<ReadonlySet<string>>(new Set());
  const [focusedId, setFocusedId] = useState<string | null>(null);
  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [archiveTarget, setArchiveTarget] = useState<PageNode | null>(null);
  const [moveTarget, setMoveTarget] = useState<PageNode | null>(null);
  const [moveError, setMoveError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const createPage = useCreatePage();
  const renamePage = useRenamePage();
  const movePage = useMovePage();
  const archivePage = useArchivePage();

  const canEdit = scope !== null && canEditRole(scope.role);

  const toggle = useCallback((id: string, open?: boolean) => {
    setExpanded((prev) => {
      const next = new Set(prev);
      const shouldOpen = open ?? !next.has(id);
      if (shouldOpen) next.add(id);
      else next.delete(id);
      return next;
    });
  }, []);

  const create = useCallback(
    (parentId: string | null) => {
      setActionError(null);
      createPage.mutate(
        { parentId },
        {
          onSuccess: (page) => {
            if (parentId) toggle(parentId, true);
            router.push(`/pages/${page.id}`);
            onNavigate?.();
          },
          onError: (error) => setActionError(describeError(error, "Could not create the page.")),
        },
      );
    },
    [createPage, router, toggle, onNavigate],
  );

  const controller = useMemo<PageTreeController>(
    () => ({
      idPrefix,
      treeRef,
      canEdit,
      activePageId,
      expanded,
      toggle,
      focusedId,
      setFocusedId,
      renamingId,
      startRename: setRenamingId,
      cancelRename: () => setRenamingId(null),
      commitRename: (node, title) => {
        setRenamingId(null);
        const next = title.trim();
        if (next === node.title) return;
        setActionError(null);
        renamePage.mutate(
          { pageId: node.id, title: next },
          {
            onError: (error) => setActionError(describeError(error, "Could not rename the page.")),
          },
        );
      },
      createChild: create,
      requestMove: (node) => {
        setMoveError(null);
        setMoveTarget(node);
      },
      requestArchive: setArchiveTarget,
      open: (node) => {
        router.push(`/pages/${node.id}`);
        onNavigate?.();
      },
    }),
    [
      idPrefix,
      canEdit,
      activePageId,
      expanded,
      toggle,
      focusedId,
      renamingId,
      create,
      renamePage,
      router,
      onNavigate,
    ],
  );

  function confirmArchive(node: PageNode) {
    archivePage.mutate(node.id, {
      onSuccess: () => {
        setArchiveTarget(null);
        setFocusedId(null);
        const current =
          scope && activePageId
            ? queryClient.getQueryData<PageDetail>(
                queryKeys.pageDetail(scope.userId, scope.workspaceId, activePageId),
              )
            : undefined;
        const insideArchived =
          activePageId === node.id || (current?.ancestors.some((a) => a.id === node.id) ?? false);
        if (insideArchived) router.push("/pages");
      },
      onError: (error) => {
        setArchiveTarget(null);
        setActionError(describeError(error, "Could not archive the page."));
      },
    });
  }

  function confirmMove(node: PageNode, parentId: string | null) {
    setMoveError(null);
    movePage.mutate(
      { pageId: node.id, parentId },
      {
        onSuccess: () => {
          setMoveTarget(null);
          if (parentId) toggle(parentId, true);
        },
        onError: (error) => setMoveError(describeError(error, "Could not move the page.")),
      },
    );
  }

  return (
    <section aria-labelledby={`${idPrefix}-heading`} className="flex min-h-0 flex-1 flex-col gap-1">
      <div className="flex h-7 items-center justify-between px-2.5">
        <h2
          id={`${idPrefix}-heading`}
          className="text-muted-foreground text-xs font-medium tracking-wide uppercase"
        >
          Page tree
        </h2>
        {canEdit ? (
          <Button
            variant="ghost"
            size="icon"
            className="size-6"
            aria-label="Create page"
            disabled={createPage.isPending}
            onClick={() => create(null)}
          >
            <FilePlus aria-hidden="true" />
          </Button>
        ) : null}
      </div>
      {actionError ? (
        <p role="alert" className="text-destructive px-2.5 text-xs">
          {actionError}
        </p>
      ) : null}
      <div className="min-h-0 flex-1 overflow-y-auto">
        {workspace.status === "error" ? (
          <div className="flex flex-col items-start gap-1 px-2.5 text-xs">
            <p role="alert" className="text-destructive">
              Could not load your workspace.
            </p>
            <Button
              variant="link"
              size="sm"
              className="h-auto p-0 text-xs"
              onClick={workspace.retry}
            >
              Retry
            </Button>
          </div>
        ) : root.isPending ? (
          <p className="text-muted-foreground flex items-center gap-2 px-2.5 text-xs">
            <Spinner label="Loading pages" /> <span aria-hidden="true">Loading…</span>
          </p>
        ) : root.isError ? (
          <div className="flex flex-col items-start gap-1 px-2.5 text-xs">
            <p role="alert" className="text-destructive">
              Could not load pages.
            </p>
            <Button
              variant="link"
              size="sm"
              className="h-auto p-0 text-xs"
              onClick={() => void root.refetch()}
            >
              Retry
            </Button>
          </div>
        ) : root.data.length === 0 ? (
          <p className="text-muted-foreground px-2.5 text-xs">
            {canEdit
              ? "No pages yet. Create your first page with the button above."
              : "No pages yet."}
          </p>
        ) : (
          <PageTreeProvider value={controller}>
            <ul role="tree" aria-label="Pages" ref={treeRef} className="flex flex-col gap-0.5">
              <TreeLevel parentId={null} level={1} />
            </ul>
          </PageTreeProvider>
        )}
      </div>
      <ArchivePageDialog
        node={archiveTarget}
        pending={archivePage.isPending}
        onConfirm={confirmArchive}
        onClose={() => setArchiveTarget(null)}
      />
      <MovePageDialog
        node={moveTarget}
        pending={movePage.isPending}
        error={moveError}
        onMove={confirmMove}
        onClose={() => setMoveTarget(null)}
      />
    </section>
  );
}
