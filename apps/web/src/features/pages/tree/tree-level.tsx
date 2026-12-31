"use client";

import { Spinner } from "@devasya/ui/components/spinner";
import { Button } from "@devasya/ui/components/button";

import { usePageChildren } from "../use-pages";
import { TreeNode } from "./tree-node";
import { usePageTree } from "./tree-context";

/** One level of the tree: the children of `parentId` (root when null), fetched on mount. */
export function TreeLevel({ parentId, level }: { parentId: string | null; level: number }) {
  const { focusedId } = usePageTree();
  const query = usePageChildren(parentId);

  if (query.isPending) {
    return (
      <li role="none" className="text-muted-foreground flex items-center gap-2 px-2 py-1 text-xs">
        <Spinner label="Loading pages" /> <span aria-hidden="true">Loading…</span>
      </li>
    );
  }
  if (query.isError) {
    return (
      <li role="none" className="flex flex-col items-start gap-1 px-2 py-1 text-xs">
        <span role="alert" className="text-destructive">
          Could not load pages.
        </span>
        <Button
          variant="link"
          size="sm"
          className="h-auto p-0 text-xs"
          onClick={() => void query.refetch()}
        >
          Retry
        </Button>
      </li>
    );
  }
  if (query.data.length === 0) {
    return parentId === null ? null : (
      <li
        role="none"
        className="text-subtle-foreground py-1 text-xs"
        style={{ paddingLeft: `${(level - 1) * 14 + 30}px` }}
      >
        No pages inside
      </li>
    );
  }
  return (
    <>
      {query.data.map((node, index) => (
        <TreeNode
          key={node.id}
          node={node}
          level={level}
          isTabStop={focusedId === null ? level === 1 && index === 0 : focusedId === node.id}
        />
      ))}
    </>
  );
}
