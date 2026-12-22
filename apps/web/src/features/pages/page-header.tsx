"use client";

import { ChevronRight, FileText } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { Spinner } from "@devasya/ui/components/spinner";

import type { PageDetail } from "@/lib/api/schemas";

import { useRenamePage } from "./use-pages";
import { useDebouncedSave, type SaveState } from "./use-debounced-title";

const STATUS_LABEL: Record<SaveState, string> = {
  idle: "",
  pending: "Unsaved changes",
  saving: "Saving…",
  saved: "Saved",
  error: "Could not save. Changes are kept here; keep typing to retry.",
};

export function Breadcrumb({ page }: { page: PageDetail }) {
  return (
    <nav aria-label="Breadcrumb" className="text-muted-foreground text-sm">
      <ol className="flex flex-wrap items-center gap-1">
        <li>
          <Link href="/pages" className="hover:text-foreground">
            Pages
          </Link>
        </li>
        {page.ancestors.map((ancestor) => (
          <li key={ancestor.id} className="flex items-center gap-1">
            <ChevronRight className="size-3.5" aria-hidden="true" />
            <Link
              href={`/pages/${ancestor.id}`}
              className="hover:text-foreground max-w-40 truncate"
            >
              {ancestor.title.trim() === "" ? "Untitled" : ancestor.title}
            </Link>
          </li>
        ))}
        <li className="flex items-center gap-1" aria-current="page">
          <ChevronRight className="size-3.5" aria-hidden="true" />
          <span className="text-foreground max-w-48 truncate">
            {page.title.trim() === "" ? "Untitled" : page.title}
          </span>
        </li>
      </ol>
    </nav>
  );
}

export function PageTitleHeader({ page }: { page: PageDetail }) {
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

  return (
    <header className="flex flex-col gap-3 pb-4">
      <Breadcrumb page={page} />
      <div className="flex items-center gap-3">
        <span
          aria-hidden="true"
          className="flex size-9 shrink-0 items-center justify-center text-2xl"
        >
          {page.icon ? page.icon : <FileText className="text-muted-foreground size-7" />}
        </span>
        {page.can_edit ? (
          <>
            <h1 className="sr-only">{page.title.trim() === "" ? "Untitled" : page.title}</h1>
            <input
              aria-label="Page title"
              value={title}
              maxLength={500}
              placeholder="Untitled"
              onChange={(event) => {
                setTitle(event.target.value);
                schedule(event.target.value);
              }}
              onBlur={() => state === "pending" && flush()}
              className="placeholder:text-muted-foreground min-w-0 flex-1 bg-transparent text-3xl font-semibold tracking-tight outline-none"
            />
          </>
        ) : (
          <h1 className="min-w-0 flex-1 truncate text-3xl font-semibold tracking-tight">
            {page.title.trim() === "" ? "Untitled" : page.title}
          </h1>
        )}
      </div>
      <p
        role="status"
        data-testid="title-save-status"
        aria-live="polite"
        data-state={state}
        className="text-muted-foreground flex h-4 items-center gap-1.5 text-xs"
      >
        {state === "saving" ? <Spinner label="" className="[&>svg]:size-3" /> : null}
        {page.can_edit ? STATUS_LABEL[state] : "Read-only"}
      </p>
    </header>
  );
}
