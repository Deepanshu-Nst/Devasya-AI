"use client";

import { usePathname } from "next/navigation";

import { PageTree } from "../pages/tree/page-tree";
import { activePageIdFromPath } from "./active-page";

export function PageTreeSection({ onNavigate }: { onNavigate?: () => void }) {
  const pathname = usePathname();
  return <PageTree activePageId={activePageIdFromPath(pathname)} onNavigate={onNavigate} />;
}
