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
    <header className="bg-background flex h-12 shrink-0 items-center gap-2 border-b px-3">
      <MobileNav />
      <button
        type="button"
        aria-label="Search and commands"
        aria-keyshortcuts="Control+K Meta+K"
        onClick={() => setPaletteOpen(true)}
        className="bg-surface text-muted-foreground hover:bg-muted flex h-8 w-full max-w-sm items-center gap-2 rounded-md border px-2.5 text-sm transition-colors"
      >
        <Search className="size-4" aria-hidden="true" />
        <span className="flex-1 text-left">Search or jump to…</span>
        {/* Touch screens have no keyboard shortcut to show. */}
        <Kbd className="hidden sm:inline-flex">{isApple ? "⌘K" : "Ctrl K"}</Kbd>
      </button>
      <div className="ml-auto flex items-center gap-2">
        <WorkspaceName />
        <ThemeToggle />
        <AccountMenu />
      </div>
    </header>
  );
}
