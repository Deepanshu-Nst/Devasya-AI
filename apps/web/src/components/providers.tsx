"use client";

import { QueryClientProvider } from "@tanstack/react-query";
import { setNonce } from "get-nonce";
import { MotionConfig } from "motion/react";
import { ThemeProvider } from "next-themes";
import { useState, type ReactNode } from "react";

import { TooltipProvider } from "@devasya/ui/components/tooltip";

import { readCspNonce } from "@/lib/csp-nonce";
import { createQueryClient } from "@/lib/query-client";

export function Providers({
  children,
  nonce,
}: {
  children: ReactNode;
  nonce?: string | undefined;
}) {
  const [queryClient] = useState(createQueryClient);
  // Radix (react-remove-scroll-bar) injects a <style> element through `get-nonce`; without the
  // per-request nonce the strict CSP blocks it. Set it once, before any dialog can mount.
  useState(() => {
    const value = nonce ?? readCspNonce();
    if (value) setNonce(value);
    return null;
  });

  return (
    <ThemeProvider
      attribute="class"
      defaultTheme="system"
      enableSystem
      disableTransitionOnChange
      nonce={nonce}
    >
      <QueryClientProvider client={queryClient}>
        {/* "user" honours prefers-reduced-motion for transform animations. */}
        <MotionConfig reducedMotion="user">
          <TooltipProvider>{children}</TooltipProvider>
        </MotionConfig>
      </QueryClientProvider>
    </ThemeProvider>
  );
}
