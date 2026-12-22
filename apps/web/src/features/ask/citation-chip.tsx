"use client";

import type { Route } from "next";
import Link from "next/link";
import { useId } from "react";

import type { Citation } from "@/lib/api/ask-schemas";
import { cn } from "@devasya/ui/lib/utils";

import { citationHref } from "./citation-link";

function Preview({ id, citation }: { id: string; citation: Citation }) {
  return (
    <span
      id={id}
      role="tooltip"
      className="bg-popover text-popover-foreground pointer-events-none invisible absolute bottom-full left-0 z-20 mb-2 flex w-72 max-w-[80vw] flex-col gap-1 rounded-md border p-3 text-left text-xs opacity-0 shadow-md transition-opacity group-focus-within:visible group-focus-within:opacity-100 group-hover:visible group-hover:opacity-100"
    >
      <span className="text-sm font-medium">{citation.page_title || "Untitled"}</span>
      {citation.heading_path.length > 0 ? (
        <span className="text-muted-foreground">{citation.heading_path.join(" › ")}</span>
      ) : null}
      {citation.available ? (
        <span className="text-muted-foreground line-clamp-4">{citation.excerpt}</span>
      ) : (
        <span className="text-muted-foreground">This source is no longer available.</span>
      )}
    </span>
  );
}

const chipClass =
  "inline-flex h-5 min-w-5 items-center justify-center rounded-md border px-1 align-baseline text-[11px] leading-none font-medium";

/** A `[S1]` marker bound to a validated citation from the final message. */
export function CitationChip({
  citation,
  conversationId,
}: {
  citation: Citation;
  conversationId: string | null;
}) {
  const previewId = useId();
  const href = citationHref(citation, conversationId);
  return (
    <span className="group relative mx-0.5 inline-block">
      {href ? (
        <Link
          href={href as Route}
          aria-describedby={previewId}
          aria-label={`Source ${citation.ref}: ${citation.page_title || "Untitled"}`}
          data-testid="citation-chip"
          data-citation-ref={citation.ref}
          className={cn(
            chipClass,
            "border-accent/40 bg-accent/10 text-accent hover:bg-accent/20 focus-visible:ring-ring no-underline outline-none focus-visible:ring-2",
          )}
        >
          {citation.ref}
        </Link>
      ) : (
        <span
          tabIndex={0}
          aria-describedby={previewId}
          aria-label={`Source ${citation.ref}: unavailable`}
          data-testid="citation-chip-unavailable"
          data-citation-ref={citation.ref}
          className={cn(
            chipClass,
            "text-muted-foreground border-dashed line-through outline-none focus-visible:ring-2",
          )}
        >
          {citation.ref}
        </span>
      )}
      <Preview id={previewId} citation={citation} />
    </span>
  );
}
