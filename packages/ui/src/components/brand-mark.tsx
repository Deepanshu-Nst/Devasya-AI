import type * as React from "react";

import { cn } from "../lib/utils";

export interface BrandMarkProps extends Omit<React.ComponentProps<"svg">, "children"> {
  /** Accessible name; decorative (aria-hidden) when omitted. */
  title?: string;
}

/**
 * The Devasya mark: a plain "D" cut out of a small ink tile. Solid ink (near-black on light,
 * near-white on dark), no gradient and no glow.
 */
export function BrandMark({ className, title, ...props }: BrandMarkProps) {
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
      <rect width="24" height="24" rx="6" style={{ fill: "var(--primary)" }} />
      <path
        fillRule="evenodd"
        clipRule="evenodd"
        style={{ fill: "var(--primary-foreground)" }}
        d="M7.5 6h4.25a6 6 0 0 1 0 12H7.5V6Zm2.25 2.1v7.8h2a3.9 3.9 0 0 0 0-7.8h-2Z"
      />
    </svg>
  );
}

/** The Devasya wordmark: the mark beside "Devasya" set in the serif. */
export function BrandWordmark({
  className,
  markClassName,
  ...props
}: Omit<React.ComponentProps<"span">, "children"> & { markClassName?: string }) {
  return (
    <span className={cn("inline-flex items-center gap-2", className)} {...props}>
      <BrandMark className={cn("size-6", markClassName)} />
      <span className="font-serif text-[1.0625rem] leading-none font-semibold tracking-[-0.01em]">
        Devasya
      </span>
    </span>
  );
}
