import type { Route } from "next";
import Link from "next/link";

import type { Citation, RetrievalExplanation } from "@/lib/api/ask-schemas";

import { citationHref } from "./citation-link";

/**
 * "graph + lexical · rank 2 · score 0.842", or null when the server sent no explanation. Used
 * only as a tooltip; retrieval internals are not part of the visible source text.
 */
export function explainSource(explanation: RetrievalExplanation | null | undefined): string | null {
  if (!explanation) return null;
  const parts: string[] = [];
  const channels = explanation.channels?.length
    ? explanation.channels
    : explanation.channel
      ? [explanation.channel]
      : [];
  if (channels.length > 0) parts.push(channels.join(" + "));
  if (typeof explanation.rank === "number") parts.push(`rank ${explanation.rank}`);
  if (typeof explanation.score === "number") parts.push(`score ${explanation.score.toFixed(3)}`);
  if (explanation.reason) parts.push(explanation.reason);
  return parts.length > 0 ? parts.join(" · ") : null;
}

/**
 * V0/V1: the sources of a workspace answer as one quiet row of page links ("From your
 * pages"). Each item keeps `data-testid="source-item"`; the excerpt is the tooltip.
 */
export function SourcesRow({
  citations,
  conversationId,
}: {
  citations: readonly Citation[];
  conversationId: string | null;
}) {
  if (citations.length === 0) return null;
  const sorted = [...citations].sort((a, b) => a.ordinal - b.ordinal);
  return (
    <section
      aria-label="From your pages"
      data-testid="answer-sources"
      className="flex flex-wrap items-center gap-1.5 text-xs"
    >
      <h4 className="text-muted-foreground mr-0.5 font-medium">From your pages</h4>
      {sorted.map((citation) => {
        const href = citationHref(citation, conversationId);
        const section = citation.heading_path.join(" › ");
        const title = citation.page_title || "Untitled";
        const tooltip = citation.available
          ? [section, citation.excerpt].filter(Boolean).join(" · ")
          : "This source was edited or removed since the answer was written.";
        return (
          <span
            key={citation.ref}
            data-testid="source-item"
            data-citation-ref={citation.ref}
            title={tooltip}
            className="bg-surface-muted hover:bg-muted inline-flex h-6 max-w-60 items-center gap-1.5 rounded-full pr-2.5 pl-1 transition-colors"
          >
            <span className="bg-surface text-muted-foreground inline-flex h-4 min-w-4 items-center justify-center rounded-full px-1 text-[10px] font-semibold tabular-nums">
              {citation.ref}
            </span>
            {href ? (
              <Link
                href={href as Route}
                className="text-foreground/85 hover:text-accent truncate font-medium transition-colors"
              >
                {title}
              </Link>
            ) : (
              <span className="text-muted-foreground truncate">{title} · unavailable</span>
            )}
          </span>
        );
      })}
    </section>
  );
}

/** The validated citations of a final message, in label order. */
export function SourceList({
  citations,
  conversationId,
}: {
  citations: readonly Citation[];
  conversationId: string | null;
}) {
  if (citations.length === 0) return null;
  const sorted = [...citations].sort((a, b) => a.ordinal - b.ordinal);
  return (
    <section aria-label="Sources" className="flex flex-col gap-1.5">
      <h4 className="text-muted-foreground text-xs font-medium">Sources</h4>
      <ol className="flex flex-col gap-1.5">
        {sorted.map((citation) => {
          const href = citationHref(citation, conversationId);
          const section = citation.heading_path.join(" › ");
          const why = explainSource(citation.explanation);
          return (
            <li
              key={citation.ref}
              data-testid="source-item"
              data-citation-ref={citation.ref}
              // Retrieval details (channel, rank, score) stay out of the visible text.
              title={why ? `Why this source: ${why}` : undefined}
              className="bg-surface-muted flex gap-2.5 rounded-xl px-3 py-2.5 text-xs"
            >
              <span className="text-muted-foreground font-semibold tabular-nums">
                {citation.ref}
              </span>
              <div className="flex min-w-0 flex-col gap-0.5">
                {href ? (
                  <Link
                    href={href as Route}
                    className="text-accent font-medium underline-offset-2 hover:underline"
                  >
                    {citation.page_title || "Untitled"}
                  </Link>
                ) : (
                  <span className="text-muted-foreground font-medium">
                    {citation.page_title || "Untitled"} · unavailable
                  </span>
                )}
                {section ? <span className="text-muted-foreground">{section}</span> : null}
                {citation.available ? (
                  <span className="text-muted-foreground line-clamp-2">{citation.excerpt}</span>
                ) : (
                  <span className="text-muted-foreground italic">
                    This source was edited or removed since the answer was written.
                  </span>
                )}
              </div>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
