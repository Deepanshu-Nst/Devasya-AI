"use client";

import { ArrowUpRight, Globe } from "lucide-react";
import { useId } from "react";

import type { WebSource } from "@/lib/api/ask-schemas";
import { cn } from "@devasya/ui/lib/utils";

import { safeHref } from "./markdown";

/** "example.com" for a URL, without "www.". */
export function hostOf(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return "";
  }
}

export function webSourceMap(sources: readonly WebSource[] | undefined): Map<string, WebSource> {
  return new Map((sources ?? []).map((source) => [source.ref, source]));
}

const chipClass =
  "inline-flex h-[1.125rem] -translate-y-px items-center gap-0.5 rounded-[5px] px-1 align-middle font-sans text-[10.5px] leading-none font-semibold tabular-nums transition-colors";

/**
 * A `[W1]` marker bound to a web source: a small external link that opens in a new tab.
 * Only http(s) URLs become links; anything else stays inert text.
 */
export function WebCitationChip({ source }: { source: WebSource }) {
  const previewId = useId();
  const href = safeHref(source.url);
  const title = source.title || hostOf(source.url) || "Web page";
  if (!href) {
    return (
      <span
        data-testid="web-citation-unsafe"
        data-citation-ref={source.ref}
        className="text-muted-foreground mx-0.5 font-sans text-xs"
      >
        [{source.ref}]
      </span>
    );
  }
  return (
    <span className="group relative mx-0.5 inline-block">
      <a
        href={href}
        target="_blank"
        rel="noopener noreferrer"
        aria-describedby={previewId}
        aria-label={`Web source ${source.ref}: ${title} (opens in a new tab)`}
        data-testid="web-citation-chip"
        data-citation-ref={source.ref}
        className={cn(
          chipClass,
          "bg-muted text-foreground/75 hover:bg-foreground hover:text-background focus-visible:ring-ring no-underline outline-none focus-visible:ring-2",
        )}
      >
        {source.ref}
        <ArrowUpRight className="size-2.5" aria-hidden="true" />
      </a>
      <span
        id={previewId}
        role="tooltip"
        className="bg-popover text-popover-foreground pointer-events-none invisible absolute bottom-full left-0 z-20 mb-2 flex w-72 max-w-[80vw] flex-col gap-1 rounded-xl border p-3.5 text-left font-sans text-xs leading-relaxed opacity-0 shadow-md transition-opacity duration-150 group-focus-within:visible group-focus-within:opacity-100 group-hover:visible group-hover:opacity-100"
      >
        <span className="text-sm font-medium">{title}</span>
        <span className="text-muted-foreground">{hostOf(href)}</span>
        {source.snippet ? (
          <span className="text-muted-foreground line-clamp-4">{source.snippet}</span>
        ) : null}
      </span>
    </span>
  );
}

/** The web pages an answer used, as a quiet list under it. */
export function WebSourcesList({ sources }: { sources: readonly WebSource[] | undefined }) {
  if (!sources || sources.length === 0) return null;
  return (
    <section
      aria-label="Web sources"
      data-testid="web-sources"
      className="flex flex-col gap-1.5 font-sans"
    >
      <h4 className="text-muted-foreground flex items-center gap-1.5 text-xs font-medium">
        <Globe className="size-3.5" aria-hidden="true" /> Web sources
      </h4>
      <ol className="flex flex-col gap-1">
        {sources.map((source) => {
          const href = safeHref(source.url);
          const title = source.title || hostOf(source.url) || "Web page";
          return (
            <li
              key={source.ref}
              data-testid="web-source-item"
              data-citation-ref={source.ref}
              className="flex min-w-0 items-baseline gap-2 text-xs"
            >
              <span className="text-muted-foreground w-6 shrink-0 font-semibold tabular-nums">
                {source.ref}
              </span>
              <span className="flex min-w-0 flex-col">
                {href ? (
                  <a
                    href={href}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="text-foreground/90 truncate font-medium underline-offset-2 hover:underline"
                  >
                    {title}
                  </a>
                ) : (
                  <span className="text-muted-foreground truncate font-medium">{title}</span>
                )}
                <span className="text-muted-foreground truncate">
                  {hostOf(source.url)}
                  {source.snippet ? ` · ${source.snippet}` : ""}
                </span>
              </span>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
