"use client";

import { ChevronRight, FilePlus, FileText } from "lucide-react";
import Link from "next/link";
import type { KeyboardEvent } from "react";

import {
  ContextMenu,
  ContextMenuContent,
  ContextMenuItem,
  ContextMenuSeparator,
  ContextMenuTrigger,
} from "@devasya/ui/components/context-menu";
import { cn } from "@devasya/ui/lib/utils";

import type { PageNode } from "@/lib/api/schemas";

import { displayTitle, usePageTree } from "./tree-context";
import { RenameInput } from "./rename-input";
import { TreeLevel } from "./tree-level";

function focusItem(item: Element | null | undefined): void {
  if (item instanceof HTMLElement) item.focus();
}

export function TreeNode({
  node,
  level,
  isTabStop,
}: {
  node: PageNode;
  level: number;
  isTabStop: boolean;
}) {
  const tree = usePageTree();
  const expanded = node.has_children && tree.expanded.has(node.id);
  const active = tree.activePageId === node.id;
  const renaming = tree.renamingId === node.id;
  const labelId = `${tree.idPrefix}-${node.id}`;

  function onKeyDown(event: KeyboardEvent<HTMLLIElement>) {
    if (event.target !== event.currentTarget) return; // keys inside the rename input
    const items = Array.from(
      tree.treeRef.current?.querySelectorAll<HTMLElement>('[role="treeitem"]') ?? [],
    );
    const index = items.indexOf(event.currentTarget);
    let handled = true;
    switch (event.key) {
      case "ArrowDown":
        focusItem(items[index + 1]);
        break;
      case "ArrowUp":
        focusItem(items[index - 1]);
        break;
      case "Home":
        focusItem(items[0]);
        break;
      case "End":
        focusItem(items[items.length - 1]);
        break;
      case "ArrowRight":
        if (!node.has_children) break;
        if (!expanded) tree.toggle(node.id, true);
        else focusItem(items[index + 1]);
        break;
      case "ArrowLeft":
        if (expanded) tree.toggle(node.id, false);
        else focusItem(event.currentTarget.parentElement?.closest('[role="treeitem"]'));
        break;
      case "Enter":
        tree.open(node);
        break;
      case "F2":
        if (tree.canEdit) tree.startRename(node.id);
        break;
      case "Delete":
        if (tree.canEdit) tree.requestArchive(node);
        break;
      default:
        handled = false;
    }
    if (handled) {
      event.preventDefault();
      event.stopPropagation();
    }
  }

  const row = (
    <div
      data-active={active || undefined}
      className={cn(
        "tree-row group/row flex h-8 items-center gap-1 rounded-md pr-1 text-sm transition-colors",
        active
          ? "bg-accent-subtle text-accent"
          : "text-muted-foreground hover:bg-muted hover:text-foreground",
      )}
      style={{ paddingLeft: `${(level - 1) * 12 + 4}px` }}
    >
      <button
        type="button"
        tabIndex={-1}
        aria-hidden="true"
        onClick={() => tree.toggle(node.id)}
        className={cn(
          "flex size-5 shrink-0 items-center justify-center rounded-sm",
          !node.has_children && "invisible",
        )}
      >
        <ChevronRight className={cn("size-3.5 transition-transform", expanded && "rotate-90")} />
      </button>
      <span aria-hidden="true" className="flex size-4 shrink-0 items-center justify-center text-sm">
        {node.icon ? node.icon : <FileText className="size-4" />}
      </span>
      {renaming ? (
        <RenameInput
          initial={node.title}
          onCommit={(title) => tree.commitRename(node, title)}
          onCancel={() => tree.cancelRename(node.id)}
        />
      ) : (
        <Link
          href={`/pages/${node.id}`}
          tabIndex={-1}
          id={labelId}
          title={displayTitle(node.title)}
          className="min-w-0 flex-1 truncate"
          onDoubleClick={(event) => {
            if (!tree.canEdit) return;
            event.preventDefault();
            tree.startRename(node.id);
          }}
        >
          {displayTitle(node.title)}
        </Link>
      )}
      {tree.canEdit && !renaming ? (
        <button
          type="button"
          tabIndex={-1}
          aria-label={`Create a page inside ${displayTitle(node.title)}`}
          onClick={() => tree.createChild(node.id)}
          className="hover:bg-background flex size-5 shrink-0 items-center justify-center rounded-sm opacity-0 group-hover/row:opacity-100 focus-visible:opacity-100"
        >
          <FilePlus className="size-3.5" aria-hidden="true" />
        </button>
      ) : null}
    </div>
  );

  return (
    <li
      role="treeitem"
      aria-level={level}
      aria-expanded={node.has_children ? expanded : undefined}
      aria-selected={active}
      aria-current={active ? "page" : undefined}
      aria-labelledby={renaming ? undefined : labelId}
      aria-label={renaming ? "Renaming page" : undefined}
      tabIndex={isTabStop ? 0 : -1}
      data-page-id={node.id}
      onKeyDown={onKeyDown}
      onFocus={(event) => {
        if (event.target === event.currentTarget) tree.setFocusedId(node.id);
      }}
      className="outline-none"
    >
      {tree.canEdit ? (
        <ContextMenu>
          <ContextMenuTrigger asChild>{row}</ContextMenuTrigger>
          <ContextMenuContent>
            <ContextMenuItem onSelect={() => tree.createChild(node.id)}>
              New page inside
            </ContextMenuItem>
            <ContextMenuItem onSelect={() => tree.startRename(node.id)}>Rename</ContextMenuItem>
            <ContextMenuItem onSelect={() => tree.requestMove(node)}>Move to…</ContextMenuItem>
            <ContextMenuSeparator />
            <ContextMenuItem destructive onSelect={() => tree.requestArchive(node)}>
              Archive
            </ContextMenuItem>
          </ContextMenuContent>
        </ContextMenu>
      ) : (
        row
      )}
      {expanded ? (
        <ul role="group">
          <TreeLevel parentId={node.id} level={level + 1} />
        </ul>
      ) : null}
    </li>
  );
}
