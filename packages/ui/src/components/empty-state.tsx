import type { LucideIcon } from "lucide-react";
import type * as React from "react";

import { cn } from "../lib/utils";

export interface EmptyStateProps extends Omit<React.ComponentProps<"section">, "title"> {
  icon: LucideIcon;
  title: string;
  description: React.ReactNode;
  actions?: React.ReactNode;
  /** Heading level element to render for the title. */
  headingAs?: "h1" | "h2" | "h3";
}

export function EmptyState({
  icon: Icon,
  title,
  description,
  actions,
  headingAs: Heading = "h2",
  className,
  children,
  ...props
}: EmptyStateProps) {
  return (
    <section
      className={cn(
        "bg-surface mx-auto flex w-full max-w-xl flex-col items-center gap-4 rounded-xl border border-dashed px-6 py-12 text-center",
        className,
      )}
      {...props}
    >
      <span className="bg-accent-subtle text-accent flex size-11 items-center justify-center rounded-lg">
        <Icon className="size-5" aria-hidden="true" />
      </span>
      <div className="flex flex-col gap-1.5">
        <Heading className="text-lg font-semibold tracking-tight">{title}</Heading>
        <p className="text-muted-foreground text-sm text-balance">{description}</p>
      </div>
      {children}
      {actions ? (
        <div className="flex flex-wrap items-center justify-center gap-2">{actions}</div>
      ) : null}
    </section>
  );
}
