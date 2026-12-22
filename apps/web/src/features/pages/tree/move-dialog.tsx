"use client";

import { ChevronRight, FileText, Home } from "lucide-react";
import { useState } from "react";

import { Button } from "@devasya/ui/components/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@devasya/ui/components/dialog";
import { cn } from "@devasya/ui/lib/utils";

import type { PageNode } from "@/lib/api/schemas";

import { usePageChildren } from "../use-pages";
import { displayTitle } from "./tree-context";

interface PickerProps {
  parentId: string | null;
  excludeId: string;
  level: number;
  selected: string | null | undefined;
  onSelect: (id: string) => void;
}

function PickerLevel({ parentId, excludeId, level, selected, onSelect }: PickerProps) {
  const query = usePageChildren(parentId);
  const [open, setOpen] = useState<ReadonlySet<string>>(new Set());

  if (query.isPending) return <li className="text-muted-foreground px-2 py-1 text-xs">Loading…</li>;
  if (query.isError) {
    return (
      <li role="alert" className="text-destructive px-2 py-1 text-xs">
        Could not load pages.
      </li>
    );
  }
  return (
    <>
      {query.data
        .filter((node) => node.id !== excludeId) // a page cannot move into itself or its subtree
        .map((node) => (
          <li key={node.id}>
            <div
              className="flex items-center gap-1"
              style={{ paddingLeft: `${(level - 1) * 16}px` }}
            >
              <button
                type="button"
                aria-label={
                  open.has(node.id)
                    ? `Collapse ${displayTitle(node.title)}`
                    : `Expand ${displayTitle(node.title)}`
                }
                aria-expanded={open.has(node.id)}
                className={cn(
                  "flex size-6 items-center justify-center",
                  !node.has_children && "invisible",
                )}
                onClick={() =>
                  setOpen((prev) => {
                    const next = new Set(prev);
                    if (!next.delete(node.id)) next.add(node.id);
                    return next;
                  })
                }
              >
                <ChevronRight
                  className={cn("size-3.5 transition-transform", open.has(node.id) && "rotate-90")}
                  aria-hidden="true"
                />
              </button>
              <TargetButton
                selected={selected === node.id}
                onClick={() => onSelect(node.id)}
                icon={node.icon ?? <FileText className="size-4" aria-hidden="true" />}
                label={displayTitle(node.title)}
              />
            </div>
            {open.has(node.id) ? (
              <ul>
                <PickerLevel
                  parentId={node.id}
                  excludeId={excludeId}
                  level={level + 1}
                  selected={selected}
                  onSelect={onSelect}
                />
              </ul>
            ) : null}
          </li>
        ))}
    </>
  );
}

function TargetButton({
  selected,
  onClick,
  icon,
  label,
}: {
  selected: boolean;
  onClick: () => void;
  icon: React.ReactNode;
  label: string;
}) {
  return (
    <button
      type="button"
      aria-pressed={selected}
      onClick={onClick}
      className={cn(
        "flex h-8 min-w-0 flex-1 items-center gap-2 rounded-md px-2 text-left text-sm",
        selected ? "bg-accent-subtle text-accent" : "hover:bg-muted",
      )}
    >
      <span aria-hidden="true" className="flex size-4 shrink-0 items-center justify-center">
        {icon}
      </span>
      <span className="truncate">{label}</span>
    </button>
  );
}

export function MovePageDialog({
  node,
  pending,
  error,
  onMove,
  onClose,
}: {
  node: PageNode | null;
  pending: boolean;
  error: string | null;
  onMove: (node: PageNode, parentId: string | null) => void;
  onClose: () => void;
}) {
  return (
    <Dialog open={node !== null} onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent showCloseButton={false}>
        {node ? (
          <MoveDialogBody
            node={node}
            pending={pending}
            error={error}
            onMove={onMove}
            onClose={onClose}
          />
        ) : null}
      </DialogContent>
    </Dialog>
  );
}

function MoveDialogBody({
  node,
  pending,
  error,
  onMove,
  onClose,
}: {
  node: PageNode;
  pending: boolean;
  error: string | null;
  onMove: (node: PageNode, parentId: string | null) => void;
  onClose: () => void;
}) {
  // undefined = nothing chosen, null = workspace root.
  const [selected, setSelected] = useState<string | null | undefined>(undefined);
  const unchanged = selected === undefined || selected === node.parent_page_id;
  return (
    <>
      <DialogHeader>
        <DialogTitle>Move “{displayTitle(node.title)}”</DialogTitle>
        <DialogDescription>
          Choose the page it should live under, or the top level.
        </DialogDescription>
      </DialogHeader>
      <ul className="max-h-64 overflow-y-auto" aria-label="Destination">
        <li>
          <div className="flex items-center gap-1 pl-6">
            <TargetButton
              selected={selected === null}
              onClick={() => setSelected(null)}
              icon={<Home className="size-4" aria-hidden="true" />}
              label="Top level (workspace root)"
            />
          </div>
        </li>
        <PickerLevel
          parentId={null}
          excludeId={node.id}
          level={1}
          selected={selected}
          onSelect={setSelected}
        />
      </ul>
      {error ? (
        <p role="alert" className="text-destructive text-sm">
          {error}
        </p>
      ) : null}
      <div className="flex justify-end gap-2">
        <Button variant="outline" onClick={onClose} disabled={pending}>
          Cancel
        </Button>
        <Button
          disabled={pending || unchanged}
          onClick={() => selected !== undefined && onMove(node, selected)}
        >
          {pending ? "Moving…" : "Move"}
        </Button>
      </div>
    </>
  );
}
