"use client";

import {
  Archive,
  ChevronRight,
  FilePlus,
  FileText,
  FolderInput,
  MoreHorizontal,
  Pencil,
  Plus,
} from "lucide-react";
import Link from "next/link";
import {
  useRef,
  type ComponentType,
  type CSSProperties,
  type KeyboardEvent,
  type ReactNode,
} from "react";

import {
  ContextMenu,
  ContextMenuContent,
  ContextMenuItem,
  ContextMenuSeparator,
  ContextMenuTrigger,
} from "@devasya/ui/components/context-menu";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@devasya/ui/components/dropdown-menu";
import { cn } from "@devasya/ui/lib/utils";

import type { PageNode } from "@/lib/api/schemas";

import { displayTitle, usePageTree } from "./tree-context";
import { RenameInput } from "./rename-input";
import { TreeLevel } from "./tree-level";

/** Indent per tree level, in px. */
const INDENT = 14;

const ROW_BUTTON =
  "text-muted-foreground hover:bg-background hover:text-foreground data-[state=open]:bg-background data-[state=open]:text-foreground flex size-5 items-center justify-center rounded-sm transition-colors";

function focusItem(item: Element | null | undefined): void {
  if (item instanceof HTMLElement) item.focus();
}

type MenuItemComponent = ComponentType<{
  onSelect?: () => void;
  destructive?: boolean;
  children?: ReactNode;
}>;

/** The same actions in the right-click menu and the "…" menu. */
function ActionItems({
  onCreate,
  onRename,
  onMove,
  onArchive,
  Item,
  Separator,
}: {
  onCreate: () => void;
  onRename: () => void;
  onMove: () => void;
  onArchive: () => void;
  Item: MenuItemComponent;
  Separator: ComponentType;
}) {
  return (
    <>
      <Item onSelect={onCreate}>
        <FilePlus aria-hidden="true" /> New page inside
      </Item>
      <Item onSelect={onRename}>
        <Pencil aria-hidden="true" /> Rename
      </Item>
      <Item onSelect={onMove}>
        <FolderInput aria-hidden="true" /> Move to…
      </Item>
      <Separator />
      <Item destructive onSelect={onArchive}>
        <Archive aria-hidden="true" /> Archive
      </Item>
    </>
  );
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

  const title = displayTitle(node.title);
  // Radix returns focus to the "…" trigger on close; send it to the tree item instead,
  // or leave it alone when the rename input took it.
  const renameFromMenu = useRef(false);

  const row = (
    <div
      data-active={active || undefined}
      className={cn(
        "tree-row group/row relative flex h-7 items-center gap-1 rounded-md pr-1 text-sm transition-colors duration-150",
        active
          ? "bg-accent-subtle text-foreground font-medium"
          : "text-sidebar-foreground hover:bg-sidebar-accent hover:text-foreground",
      )}
      style={{ paddingLeft: `${(level - 1) * INDENT + 4}px` }}
    >
      <button
        type="button"
        tabIndex={-1}
        aria-hidden="true"
        onClick={() => tree.toggle(node.id)}
        className={cn(
          "text-subtle-foreground hover:bg-muted hover:text-foreground flex size-5 shrink-0 items-center justify-center rounded-sm transition-colors",
          !node.has_children && "invisible",
        )}
      >
        <ChevronRight
          className={cn(
            "size-3.5 transition-transform duration-200 ease-(--ease-soft) motion-reduce:transition-none",
            expanded && "rotate-90",
          )}
        />
      </button>
      <span
        aria-hidden="true"
        className="flex size-5 shrink-0 items-center justify-center text-[15px] leading-none"
      >
        {node.icon ? (
          node.icon
        ) : (
          <FileText
            className={cn("size-4", active ? "text-accent" : "text-subtle-foreground")}
            strokeWidth={1.75}
          />
        )}
      </span>
      {renaming ? (
        <RenameInput
          initial={node.title}
          onCommit={(value) => tree.commitRename(node, value)}
          onCancel={() => tree.cancelRename(node.id)}
        />
      ) : (
        <Link
          href={`/pages/${node.id}`}
          tabIndex={-1}
          id={labelId}
          title={title}
          className="min-w-0 flex-1 truncate pl-0.5"
          onDoubleClick={(event) => {
            if (!tree.canEdit) return;
            event.preventDefault();
            tree.startRename(node.id);
          }}
        >
          {title}
        </Link>
      )}
      {tree.canEdit && !renaming ? (
        <span className="flex shrink-0 items-center gap-0.5 opacity-0 transition-opacity group-hover/row:opacity-100 has-focus-visible:opacity-100 has-[[data-state=open]]:opacity-100">
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <button
                type="button"
                tabIndex={-1}
                aria-label={`More actions for ${title}`}
                className={ROW_BUTTON}
              >
                <MoreHorizontal className="size-3.5" aria-hidden="true" />
              </button>
            </DropdownMenuTrigger>
            <DropdownMenuContent
              align="start"
              onCloseAutoFocus={(event) => {
                event.preventDefault();
                if (renameFromMenu.current) {
                  renameFromMenu.current = false;
                  return;
                }
                // Leave focus alone when a dialog (move, archive) already took it.
                const item = document.querySelector(`[data-page-id="${node.id}"]`);
                const current = document.activeElement;
                if (!current || current === document.body || item?.contains(current)) {
                  focusItem(item);
                }
              }}
            >
              <ActionItems
                onCreate={() => tree.createChild(node.id)}
                onRename={() => {
                  renameFromMenu.current = true;
                  tree.startRename(node.id);
                }}
                onMove={() => tree.requestMove(node)}
                onArchive={() => tree.requestArchive(node)}
                Item={DropdownMenuItem}
                Separator={DropdownMenuSeparator}
              />
            </DropdownMenuContent>
          </DropdownMenu>
          <button
            type="button"
            tabIndex={-1}
            aria-label={`Create a page inside ${title}`}
            onClick={() => tree.createChild(node.id)}
            className={ROW_BUTTON}
          >
            <Plus className="size-3.5" aria-hidden="true" />
          </button>
        </span>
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
            <ActionItems
              onCreate={() => tree.createChild(node.id)}
              onRename={() => tree.startRename(node.id)}
              onMove={() => tree.requestMove(node)}
              onArchive={() => tree.requestArchive(node)}
              Item={ContextMenuItem}
              Separator={ContextMenuSeparator}
            />
          </ContextMenuContent>
        </ContextMenu>
      ) : (
        row
      )}
      {expanded ? (
        <ul
          role="group"
          // Indentation guide under this item's chevron; shown while the tree is hovered.
          style={{ "--guide": `${(level - 1) * INDENT + 13.5}px` } as CSSProperties}
          className="animate-in fade-in-0 slide-in-from-top-1 before:bg-border relative flex flex-col gap-px pt-px duration-150 before:absolute before:inset-y-0.5 before:left-(--guide) before:w-px before:opacity-60 before:transition-opacity group-hover/tree:before:opacity-100 motion-reduce:animate-none"
        >
          <TreeLevel parentId={node.id} level={level + 1} />
        </ul>
      ) : null}
    </li>
  );
}
