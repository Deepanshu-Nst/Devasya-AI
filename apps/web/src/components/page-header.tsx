import type { ReactNode } from "react";

/**
 * The one header for app pages (Pages, Search, Review, Settings, Conversations…): a 24px
 * title, an optional one-line description, and optional actions aligned to the end.
 * Pages lay it out in a `flex flex-col gap-6` (or wider) column; the header adds 8px.
 */
export function PageHeader({
  title,
  description,
  children,
}: {
  title: string;
  description?: ReactNode;
  /** Actions, such as a primary "New …" button. */
  children?: ReactNode;
}) {
  return (
    <header className="animate-fade-rise flex flex-wrap items-end justify-between gap-x-6 gap-y-3 pb-2">
      <div className="flex min-w-0 flex-col gap-1.5">
        {/* A short brand rule: the same gradient as the mark, once per page. */}
        <span aria-hidden="true" className="bg-brand-gradient mb-1 h-1 w-7 rounded-full" />
        <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
        {description ? (
          <p className="text-muted-foreground max-w-prose text-sm text-pretty">{description}</p>
        ) : null}
      </div>
      {children ? <div className="flex shrink-0 items-center gap-2">{children}</div> : null}
    </header>
  );
}
