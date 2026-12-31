"use client";

import { useQuery } from "@tanstack/react-query";
import { Search as SearchIcon, SearchX } from "lucide-react";
import type { Route } from "next";
import Link from "next/link";
import { useState, type FormEvent } from "react";

import { Badge } from "@devasya/ui/components/badge";
import { Button } from "@devasya/ui/components/button";
import { EmptyState } from "@devasya/ui/components/empty-state";
import { Input } from "@devasya/ui/components/input";
import { Spinner } from "@devasya/ui/components/spinner";

import { PageHeader } from "@/components/page-header";
import { isApiError } from "@/lib/api/errors";
import { searchWorkspace } from "@/lib/api/search";
import type { SearchMode } from "@/lib/api/search-schemas";
import { queryKeys } from "@/lib/query-keys";

import { useWorkspaceScope } from "../workspace/use-workspace";
import { pageRoute } from "./route";

const MODES: { value: SearchMode; label: string; hint: string }[] = [
  { value: "hybrid", label: "Best match", hint: "Exact words and related passages" },
  { value: "lexical", label: "Exact words", hint: "Only passages with these words" },
  { value: "semantic", label: "By meaning", hint: "Related passages, even with different words" },
];

function errorMessage(error: unknown): string {
  if (isApiError(error)) {
    if (error.code === "semantic_search_unavailable") {
      return "Search by meaning isn't available right now. Try Exact words.";
    }
    if (error.code === "retrieval_timeout") return "Search took too long. Try again.";
    if (error.kind === "network") return "Can't reach Devasya. Check your connection.";
  }
  return "Search failed. Please try again.";
}

export function SearchView() {
  const scope = useWorkspaceScope();
  const [text, setText] = useState("");
  const [mode, setMode] = useState<SearchMode>("hybrid");
  const [submitted, setSubmitted] = useState<{ query: string; mode: SearchMode } | null>(null);

  const query = useQuery({
    queryKey: scope
      ? queryKeys.search(
          scope.userId,
          scope.workspaceId,
          submitted?.mode ?? "",
          submitted?.query ?? "",
        )
      : ["user", "pending", "search"],
    queryFn: ({ signal }) => {
      if (!scope || !submitted) throw new Error("No search");
      return searchWorkspace(scope.workspaceId, submitted, signal);
    },
    enabled: scope !== null && submitted !== null,
    retry: false,
    // Pages change from the chat and from approved changes: never serve stale results.
    staleTime: 0,
  });

  function onSubmit(event: FormEvent) {
    event.preventDefault();
    const trimmed = text.trim();
    if (trimmed) setSubmitted({ query: trimmed, mode });
  }

  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-6">
      <PageHeader
        title="Search"
        description="Find a passage in your pages. Results open the page at that spot."
      />
      <form onSubmit={onSubmit} role="search" className="flex flex-col gap-3">
        <div className="flex gap-2">
          <Input
            type="search"
            aria-label="Search your workspace"
            placeholder="Search your pages…"
            value={text}
            maxLength={500}
            onChange={(event) => setText(event.target.value)}
            className="h-10"
          />
          <Button type="submit" size="lg" disabled={!text.trim() || scope === null}>
            <SearchIcon aria-hidden="true" /> Search
          </Button>
        </div>
        <fieldset className="flex flex-wrap gap-2">
          <legend className="sr-only">Match</legend>
          {MODES.map((m) => (
            <label
              key={m.value}
              title={m.hint}
              className="text-muted-foreground hover:text-foreground has-[:checked]:border-accent/30 has-[:checked]:bg-accent-subtle has-[:checked]:text-accent has-[:focus-visible]:ring-ring bg-surface inline-flex h-7 cursor-pointer items-center rounded-full border px-3 text-xs font-medium transition-colors has-[:focus-visible]:ring-2"
            >
              <input
                type="radio"
                name="search-mode"
                value={m.value}
                checked={mode === m.value}
                onChange={() => {
                  setMode(m.value);
                  if (submitted && text.trim() === submitted.query) {
                    setSubmitted({ query: submitted.query, mode: m.value });
                  }
                }}
                className="sr-only"
              />
              {m.label}
            </label>
          ))}
        </fieldset>
      </form>

      <div aria-live="polite">
        {submitted === null ? (
          <EmptyState
            icon={SearchIcon}
            title="Search your workspace"
            description="Type a few words or a question."
          />
        ) : query.isPending ? (
          <p className="text-muted-foreground flex items-center gap-2 text-sm">
            <Spinner label="Searching" /> Searching…
          </p>
        ) : query.isError ? (
          <div role="alert" className="flex flex-col items-start gap-2 text-sm">
            <p className="text-destructive">{errorMessage(query.error)}</p>
            <Button variant="outline" size="sm" onClick={() => void query.refetch()}>
              Retry
            </Button>
          </div>
        ) : query.data.results.length === 0 ? (
          <EmptyState
            icon={SearchX}
            title="No results"
            description={`Nothing in this workspace matches “${submitted.query}”. Try other words.`}
          />
        ) : (
          <>
            <ol aria-label="Search results" className="flex flex-col gap-2.5">
              {query.data.results.map((hit) => {
                const href = pageRoute(hit.citation.route);
                return (
                  <li
                    key={hit.block_id}
                    data-testid="search-result"
                    className="bg-surface hover:border-border-strong flex flex-col gap-1.5 rounded-xl border px-4 py-3.5 shadow-xs transition-colors"
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      {href ? (
                        <Link
                          href={href as Route}
                          className="text-accent font-medium underline-offset-2 hover:underline"
                        >
                          {hit.page_title || "Untitled"}
                        </Link>
                      ) : (
                        <span className="font-medium">{hit.page_title || "Untitled"}</span>
                      )}
                      <Badge variant="outline">{hit.block_type}</Badge>
                    </div>
                    {hit.heading_path.length > 0 ? (
                      <p className="text-muted-foreground text-xs">
                        {hit.heading_path.join(" › ")}
                      </p>
                    ) : null}
                    <p className="text-foreground/85 text-sm leading-relaxed break-words">
                      {hit.excerpt}
                    </p>
                  </li>
                );
              })}
            </ol>
          </>
        )}
      </div>
    </div>
  );
}
