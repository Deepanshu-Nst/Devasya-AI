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
      className="bg-popover text-popover-foreground pointer-events-none invisible absolute bottom-full left-0 z-20 mb-2 flex w-72 max-w-[80vw] translate-y-0.5 flex-col gap-1 rounded-xl border p-3.5 text-left text-xs leading-relaxed opacity-0 shadow-md transition-[opacity,transform] duration-150 group-focus-within:visible group-focus-within:translate-y-0 group-focus-within:opacity-100 group-hover:visible group-hover:translate-y-0 group-hover:opacity-100"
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
  "inline-flex h-[1.125rem] min-w-[1.125rem] -translate-y-px items-center justify-center rounded-[5px] px-1 align-middle text-[10.5px] leading-none font-semibold tabular-nums transition-colors";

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
            "bg-accent-subtle text-accent hover:bg-accent hover:text-accent-foreground focus-visible:ring-ring no-underline outline-none focus-visible:ring-2",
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
            "text-muted-foreground border border-dashed line-through outline-none focus-visible:ring-2",
          )}
        >
          {citation.ref}
        </span>
      )}
      <Preview id={previewId} citation={citation} />
    </span>
  );
}
