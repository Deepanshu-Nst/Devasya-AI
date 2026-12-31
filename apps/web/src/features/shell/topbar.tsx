"use client";

import { Search } from "lucide-react";

import { Kbd } from "@devasya/ui/components/kbd";

import { useIsApplePlatform } from "@/hooks/use-client-snapshot";
import { useUiStore } from "@/stores/ui-store";

import { AccountMenu } from "./account-menu";
import { MobileNav } from "./mobile-nav";
import { ThemeToggle } from "./theme-toggle";
import { WorkspaceName } from "./workspace-name";

export function Topbar() {
  const setPaletteOpen = useUiStore((state) => state.setPaletteOpen);
  const isApple = useIsApplePlatform();

  return (
    <header className="bg-background/80 border-border/60 supports-[backdrop-filter]:bg-background/55 z-10 flex h-12 shrink-0 items-center gap-2 border-b px-3 backdrop-blur-md sm:px-4">
      <MobileNav />
      <button
        type="button"
        aria-label="Search and commands"
        aria-keyshortcuts="Control+K Meta+K"
        onClick={() => setPaletteOpen(true)}
        className="group bg-surface-muted/80 text-muted-foreground hover:bg-surface hover:border-border hover:text-foreground focus-visible:ring-ring flex h-8 w-full max-w-xs items-center gap-2 rounded-lg border border-transparent px-2.5 text-sm transition-colors outline-none hover:shadow-xs focus-visible:ring-2"
      >
        <Search className="group-hover:text-accent size-4 transition-colors" aria-hidden="true" />
        <span className="flex-1 text-left">Search or jump to…</span>
        {/* Touch screens have no keyboard shortcut to show. */}
        <Kbd className="bg-surface hidden sm:inline-flex">{isApple ? "⌘K" : "Ctrl K"}</Kbd>
      </button>
      <div className="ml-auto flex items-center gap-1.5">
        <WorkspaceName />
        <ThemeToggle />
        <AccountMenu />
      </div>
    </header>
  );
}
