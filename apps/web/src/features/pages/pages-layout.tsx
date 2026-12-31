"use client";

import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

import { activePageIdFromPath } from "../shell/active-page";
import { PageTree } from "./tree/page-tree";

/**
 * Pages section: the page tree (create, rename, move, archive) beside the current view.
 * The tree lives here instead of the app sidebar, which is about conversations.
 */
export function PagesLayout({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  return (
    <div className="flex w-full gap-8">
      <aside
        aria-label="Page tree"
        data-testid="pages-tree-panel"
        className="border-border/70 hidden max-h-[calc(100dvh-7rem)] w-64 shrink-0 flex-col border-r pr-3 lg:sticky lg:top-0 lg:flex"
      >
        <PageTree activePageId={activePageIdFromPath(pathname)} />
      </aside>
      <div className="min-w-0 flex-1">{children}</div>
    </div>
  );
}
