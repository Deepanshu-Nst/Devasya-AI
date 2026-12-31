import type * as React from "react";

import { cn } from "../lib/utils";

/**
 * A small, calm round check for "it worked" (an applied change, a saved note). It fades in;
 * no pop or ring. Decorative (aria-hidden): the text next to it carries the meaning.
 */
export function SuccessCheck({
  className,
  ...props
}: Omit<React.ComponentProps<"span">, "children">) {
  return (
    <span
      aria-hidden="true"
      data-slot="success-check"
      className={cn(
        "animate-fade bg-success inline-flex size-4 shrink-0 items-center justify-center rounded-full",
        className,
      )}
      {...props}
    >
      <svg viewBox="0 0 16 16" className="size-[70%]" fill="none">
        <path
          d="M3.5 8.4 6.6 11.3 12.5 5"
          stroke="var(--surface)"
          strokeWidth="2"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
    </span>
  );
}
