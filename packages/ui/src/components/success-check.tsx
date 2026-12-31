import type * as React from "react";

import { cn } from "../lib/utils";

/**
 * A small round check that pops in, draws its tick and sends out one soft ring: the
 * "it worked" moment for an approved change or a saved note. Decorative (aria-hidden); the
 * text next to it carries the meaning. Static under prefers-reduced-motion.
 */
export function SuccessCheck({
  className,
  ...props
}: Omit<React.ComponentProps<"span">, "children">) {
  return (
    <span
      aria-hidden="true"
      data-slot="success-check"
      className={cn("relative inline-flex size-4 shrink-0", className)}
      {...props}
    >
      <span className="animate-ring-out bg-success/40 absolute inset-0 rounded-full" />
      <span className="animate-pop bg-success relative flex size-full items-center justify-center rounded-full">
        <svg viewBox="0 0 16 16" className="size-[70%]" fill="none">
          <path
            d="M3.5 8.4 6.6 11.3 12.5 5"
            stroke="var(--background)"
            strokeWidth="2.2"
            strokeLinecap="round"
            strokeLinejoin="round"
            strokeDasharray="24"
            className="animate-check-draw"
          />
        </svg>
      </span>
    </span>
  );
}
