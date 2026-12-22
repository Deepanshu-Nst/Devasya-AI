"use client";

import { createContext, useContext, type RefObject } from "react";

import type { PageNode } from "@/lib/api/schemas";

export interface PageTreeController {
  idPrefix: string;
  treeRef: RefObject<HTMLUListElement | null>;
  canEdit: boolean;
  activePageId: string | null;
  expanded: ReadonlySet<string>;
  toggle: (id: string, open?: boolean) => void;
  focusedId: string | null;
  setFocusedId: (id: string) => void;
  renamingId: string | null;
  startRename: (id: string) => void;
  commitRename: (node: PageNode, title: string) => void;
  cancelRename: (id: string) => void;
  createChild: (parentId: string) => void;
  requestMove: (node: PageNode) => void;
  requestArchive: (node: PageNode) => void;
  open: (node: PageNode) => void;
}

const Context = createContext<PageTreeController | null>(null);

export const PageTreeProvider = Context.Provider;

export function usePageTree(): PageTreeController {
  const value = useContext(Context);
  if (!value) throw new Error("usePageTree must be used inside <PageTree>");
  return value;
}

export function displayTitle(title: string): string {
  return title.trim() === "" ? "Untitled" : title;
}
