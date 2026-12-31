import type { ReactNode } from "react";

import { CommandPalette } from "@/features/command-palette/command-palette";
import { SampleWorkspaceBanner } from "@/features/workspace/sample-workspace";

import { Sidebar } from "./sidebar";
import { Topbar } from "./topbar";

export function AppShell({ children }: { children: ReactNode }) {
  return (
    <div className="flex h-dvh overflow-hidden">
      <a
        href="#main-content"
        className="bg-primary text-primary-foreground sr-only z-[60] rounded-md px-3 py-2 text-sm focus:not-sr-only focus:fixed focus:top-2 focus:left-2"
      >
        Skip to content
      </a>
      <Sidebar />
      <div className="bg-background flex min-w-0 flex-1 flex-col">
        <Topbar />
        <SampleWorkspaceBanner />
        <main
          id="main-content"
          tabIndex={-1}
          className="flex-1 overflow-y-auto p-4 outline-none sm:p-8"
        >
          {children}
        </main>
      </div>
      <CommandPalette />
    </div>
  );
}
