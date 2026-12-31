"use client";

import { ChevronRight } from "lucide-react";
import Link from "next/link";
import { useLayoutEffect, useRef, useState, type ReactNode } from "react";

import { cn } from "@devasya/ui/lib/utils";

import type { PageDetail } from "@/lib/api/schemas";

import type { PageStatus } from "./page-status";
import { useRenamePage } from "./use-pages";
import { useDebouncedSave, type SaveState } from "./use-debounced-title";

function titleOf(title: string): string {
  return title.trim() === "" ? "Untitled" : title;
}

export function Breadcrumb({ page }: { page: PageDetail }) {
  return (
    <nav aria-label="Breadcrumb" className="text-muted-foreground min-w-0 text-sm">
      <ol className="flex min-w-0 items-center gap-0.5">
        <li className="shrink-0">
          <Link
            href="/pages"
            className="hover:bg-muted hover:text-foreground rounded-md px-1.5 py-1 transition-colors"
          >
            Pages
          </Link>
        </li>
        {page.ancestors.map((ancestor) => (
          <li key={ancestor.id} className="flex min-w-0 items-center gap-0.5">
            <ChevronRight className="text-subtle-foreground size-3.5 shrink-0" aria-hidden="true" />
            <Link
              href={`/pages/${ancestor.id}`}
              title={titleOf(ancestor.title)}
              className="hover:bg-muted hover:text-foreground flex max-w-40 min-w-0 items-center gap-1 rounded-md px-1.5 py-1 transition-colors"
            >
              {ancestor.icon ? <span aria-hidden="true">{ancestor.icon}</span> : null}
              <span className="truncate">{titleOf(ancestor.title)}</span>
            </Link>
          </li>
        ))}
        <li className="flex min-w-0 items-center gap-0.5" aria-current="page">
          <ChevronRight className="text-subtle-foreground size-3.5 shrink-0" aria-hidden="true" />
          <span className="text-foreground flex min-w-0 items-center gap-1 px-1.5 py-1">
            {page.icon ? <span aria-hidden="true">{page.icon}</span> : null}
            <span className="truncate">{titleOf(page.title)}</span>
          </span>
        </li>
      </ol>
    </nav>
  );
}

/** Title autosave state for one page; key the owner by page id. */
export function usePageTitle(page: PageDetail): {
  title: string;
  state: SaveState;
  change: (value: string) => void;
  flush: () => void;
} {
  const rename = useRenamePage();
  const [title, setTitle] = useState(page.title);
  const [syncedFrom, setSyncedFrom] = useState(page.title);
  const { state, schedule, flush } = useDebouncedSave(
    (value) => rename.mutateAsync({ pageId: page.id, title: value }),
    600,
  );

  // Adopt server-side renames (e.g. from the tree) unless the user has unsaved edits.
  if (page.title !== syncedFrom) {
    setSyncedFrom(page.title);
    if (state === "idle" || state === "saved") setTitle(page.title);
  }

  return {
    title,
    state,
    change: (value) => {
      setTitle(value);
      schedule(value);
    },
    flush: () => {
      if (state === "pending") flush();
    },
  };
}

const DOT: Record<PageStatus["tone"], string> = {
  idle: "bg-subtle-foreground",
  busy: "bg-accent animate-pulse motion-reduce:animate-none",
  ok: "bg-success",
  warn: "bg-warning",
  error: "bg-destructive",
};

/**
 * The page's single save indicator (title autosave and document sync merged, see
 * `pageStatus`). Kept quiet: a dot and a short label, in the top bar.
 */
export function SaveIndicator({
  status,
  titleState,
}: {
  status: PageStatus;
  titleState: SaveState;
}) {
  return (
    <p
      role="status"
      data-testid="title-save-status"
      aria-live="polite"
      data-state={titleState}
      data-tone={status.tone}
      className={cn(
        "flex h-5 min-w-0 items-center gap-1.5 text-xs whitespace-nowrap",
        status.tone === "error" ? "text-destructive" : "text-muted-foreground",
      )}
    >
      {status.label ? (
        <span
          aria-hidden="true"
          className={cn("size-1.5 shrink-0 rounded-full", DOT[status.tone])}
        />
      ) : null}
      <span className="truncate">{status.label}</span>
    </p>
  );
}

/** Top bar above the document: breadcrumb on the left, status and actions on the right. */
export function PageTopBar({ page, children }: { page: PageDetail; children: ReactNode }) {
  return (
    <div className="flex min-h-9 items-center justify-between gap-4">
      <Breadcrumb page={page} />
      <div className="flex shrink-0 items-center gap-3">{children}</div>
    </div>
  );
}

/** Large, wrapping title. Enter moves to the document instead of adding a line. */
export function PageTitle({
  page,
  title,
  onChange,
  onBlur,
  onEnter,
}: {
  page: PageDetail;
  title: string;
  onChange: (value: string) => void;
  onBlur: () => void;
  onEnter: () => void;
}) {
  const ref = useRef<HTMLTextAreaElement>(null);
  useLayoutEffect(() => {
    const field = ref.current;
    if (!field) return;
    field.style.height = "auto";
    field.style.height = `${field.scrollHeight}px`;
  }, [title]);

  const className =
    "w-full text-[2.25rem] leading-[1.2] font-bold tracking-[-0.025em] text-balance break-words sm:text-[2.5rem]";
  if (!page.can_edit) return <h1 className={className}>{titleOf(page.title)}</h1>;
  return (
    <>
      <h1 className="sr-only">{titleOf(page.title)}</h1>
      <textarea
        ref={ref}
        aria-label="Page title"
        value={title}
        rows={1}
        maxLength={500}
        placeholder="Untitled"
        spellCheck
        onChange={(event) => onChange(event.target.value.replace(/[\r\n]+/g, " "))}
        onKeyDown={(event) => {
          if (event.key === "Enter" && !event.nativeEvent.isComposing) {
            event.preventDefault();
            onEnter();
          }
        }}
        onBlur={onBlur}
        className={cn(
          className,
          "placeholder:text-subtle-foreground block resize-none overflow-hidden bg-transparent outline-none",
        )}
      />
    </>
  );
}
