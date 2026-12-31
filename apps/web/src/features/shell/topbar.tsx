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
    <header className="bg-background border-border z-10 flex h-12 shrink-0 items-center gap-2 border-b px-3 sm:px-4">
      <MobileNav />
      <button
        type="button"
        aria-label="Search and commands"
        aria-keyshortcuts="Control+K Meta+K"
        onClick={() => setPaletteOpen(true)}
        className="bg-surface text-muted-foreground hover:text-foreground hover:border-border-strong focus-visible:ring-ring flex h-8 w-full max-w-xs items-center gap-2 rounded-lg border px-2.5 text-sm transition-colors outline-none focus-visible:ring-2"
      >
        <Search className="size-4" aria-hidden="true" />
        <span className="flex-1 text-left">Search or jump to…</span>
        {/* Touch screens have no keyboard shortcut to show. */}
        <Kbd className="hidden sm:inline-flex">{isApple ? "⌘K" : "Ctrl K"}</Kbd>
      </button>
      <div className="ml-auto flex items-center gap-1.5">
        <WorkspaceName />
        <ThemeToggle />
        <AccountMenu />
      </div>
    </header>
  );
}
