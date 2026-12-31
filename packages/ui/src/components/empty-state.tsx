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
        "animate-fade mx-auto flex w-full max-w-lg flex-col items-center gap-4 rounded-2xl px-6 py-14 text-center",
        className,
      )}
      {...props}
    >
      <span className="bg-surface text-muted-foreground flex size-11 items-center justify-center rounded-xl border">
        <Icon className="size-5" strokeWidth={1.6} aria-hidden="true" />
      </span>
      <div className="flex max-w-sm flex-col gap-1.5">
        <Heading className="text-base font-semibold tracking-tight">{title}</Heading>
        <p className="text-muted-foreground text-sm text-balance">{description}</p>
      </div>
      {children}
      {actions ? (
        <div className="flex flex-wrap items-center justify-center gap-2">{actions}</div>
      ) : null}
    </section>
  );
}
