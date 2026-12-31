import { useId } from "react";
import type * as React from "react";

import { cn } from "../lib/utils";

export interface BrandMarkProps extends Omit<React.ComponentProps<"svg">, "children"> {
  /** Accessible name; decorative (aria-hidden) when omitted. */
  title?: string;
}

/**
 * The Devasya mark: a "D" drawn as a speech bubble (talk, ask) with a spark cut out of its
 * bowl (the assistant that acts), on a tile filled with the brand gradient. The gradient
 * follows the active accent theme through CSS variables.
 */
export function BrandMark({ className, title, ...props }: BrandMarkProps) {
  const id = `dm${useId().replace(/[^a-zA-Z0-9]/g, "")}`;
  return (
    <svg
      viewBox="0 0 24 24"
      className={cn("size-6 shrink-0", className)}
      role={title ? "img" : undefined}
      aria-label={title}
      aria-hidden={title ? undefined : true}
      focusable="false"
      {...props}
    >
      <defs>
        <linearGradient
          id={`${id}-fill`}
          x1="0"
          y1="0"
          x2="24"
          y2="24"
          gradientUnits="userSpaceOnUse"
        >
          <stop offset="0" style={{ stopColor: "var(--brand-from)" }} />
          <stop offset="1" style={{ stopColor: "var(--brand-to)" }} />
        </linearGradient>
        <linearGradient
          id={`${id}-sheen`}
          x1="0"
          y1="0"
          x2="0"
          y2="24"
          gradientUnits="userSpaceOnUse"
        >
          <stop offset="0" stopColor="#fff" stopOpacity="0.32" />
          <stop offset="0.55" stopColor="#fff" stopOpacity="0" />
        </linearGradient>
      </defs>
      <rect width="24" height="24" rx="7" fill={`url(#${id}-fill)`} />
      <rect width="24" height="24" rx="7" fill={`url(#${id}-sheen)`} />
      <path
        fillRule="evenodd"
        clipRule="evenodd"
        style={{ fill: "var(--on-brand)" }}
        d="M6.5 6.2c0-.4.3-.7.7-.7H12a6.5 6.5 0 0 1 0 13h-2l-2.6 1.9c-.4.3-.9 0-.9-.5V6.2ZM12 8.6c.35 2.15 1.25 3.05 3.4 3.4-2.15.35-3.05 1.25-3.4 3.4-.35-2.15-1.25-3.05-3.4-3.4 2.15-.35 3.05-1.25 3.4-3.4Z"
      />
    </svg>
  );
}
