"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Bot,
  FilePlus,
  FileText,
  MessageSquareText,
  Monitor,
  Moon,
  RotateCw,
  Sun,
} from "lucide-react";
import type { Route } from "next";
import { useRouter } from "next/navigation";
import { useTheme } from "next-themes";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import {
  Command,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from "@devasya/ui/components/command";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from "@devasya/ui/components/dialog";

import { pageRoute } from "@/features/search/route";
import { canEditRole, useWorkspaceScope } from "@/features/workspace/use-workspace";
import { useOptionalWorkspaceState } from "@/features/workspace/workspace-provider";
import { createPage } from "@/lib/api/endpoints";
import { isApiError } from "@/lib/api/errors";
import type { PageNode } from "@/lib/api/schemas";
import { searchWorkspace } from "@/lib/api/search";
import type { SearchHit } from "@/lib/api/search-schemas";
import { queryKeys } from "@/lib/query-keys";
import { useUiStore } from "@/stores/ui-store";

import {
  highlightParts,
  matchesCommand,
  MIN_SEARCH_CHARS,
  PALETTE_NAV,
  PALETTE_OWNER_SETTINGS,
  SEARCH_DEBOUNCE_MS,
  SEARCH_TOP_K,
} from "./palette-commands";

export { openCommandPalette } from "./open-command-palette";

const THEME_COMMANDS = [
  { value: "light", label: "Switch to light theme", icon: Sun },
  { value: "dark", label: "Switch to dark theme", icon: Moon },
  { value: "system", label: "Use system theme", icon: Monitor },
] as const;

const MAX_TITLE_MATCHES = 5;

export function CommandPalette() {
  const open = useUiStore((state) => state.paletteOpen);
  const setOpen = useUiStore((state) => state.setPaletteOpen);
  const togglePalette = useUiStore((state) => state.togglePalette);

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (event.key.toLowerCase() === "k" && (event.metaKey || event.ctrlKey)) {
        event.preventDefault();
        togglePalette();
      }
    }
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [togglePalette]);

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent
        showCloseButton={false}
        className="top-[20%] translate-y-0 gap-0 overflow-hidden p-0 sm:max-w-xl"
      >
        <DialogTitle className="sr-only">Command palette</DialogTitle>
        <DialogDescription className="sr-only">
          Search your pages, jump to a section or run an action. Use the arrow keys to move and
          Enter to open.
        </DialogDescription>
        {/* Mounted only while open, so the query resets every time the palette opens. */}
        <PaletteBody onClose={() => setOpen(false)} />
      </DialogContent>
    </Dialog>
  );
}

function useDebounced(value: string, delayMs: number): string {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), delayMs);
    return () => clearTimeout(timer);
  }, [value, delayMs]);
  return debounced;
}

function PaletteBody({ onClose }: { onClose: () => void }) {
  const router = useRouter();
  const { setTheme } = useTheme();
  const workspace = useOptionalWorkspaceState();
  const ready = workspace?.status === "ready";
  const role = ready ? workspace.workspace.role : null;
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState<string | null>(null);
  const rootRef = useRef<HTMLDivElement>(null);

  // Search results land after the user stops typing, below the "Ask" action that was first
  // while loading. If the user has not moved the selection, make the best match active so
  // Enter opens it. cmdk has no API for this (a controlled `value` leaves its
  // aria-activedescendant stale), so we send it the Home key it already handles.
  const selectBestMatch = useCallback(() => {
    const root = rootRef.current;
    if (!root) return;
    const selected = root.querySelector('[cmdk-item][aria-selected="true"]');
    if (selected && selected.getAttribute("data-value") !== "action:ask") return;
    root
      .querySelector("[cmdk-input]")
      ?.dispatchEvent(new KeyboardEvent("keydown", { key: "Home", bubbles: true }));
  }, []);
  const trimmed = query.trim();

  function run(action: () => void) {
    onClose();
    action();
  }

  const navItems = PALETTE_NAV.filter((item) => matchesCommand(trimmed, item.label, item.keywords));
  const ownerItems =
    role === "owner"
      ? PALETTE_OWNER_SETTINGS.filter((item) => matchesCommand(trimmed, item.label, item.keywords))
      : [];
  const themeItems = THEME_COMMANDS.filter((command) =>
    matchesCommand(trimmed, command.label, ["theme", "appearance"]),
  );

  return (
    <Command ref={rootRef} label="Command palette" shouldFilter={false} loop>
      <CommandInput
        placeholder="Search pages or type a command…"
        value={query}
        onValueChange={(value) => {
          setQuery(value);
          setStatus(null);
        }}
      />
      {ready ? <WorkspaceSearchStatus query={trimmed} /> : null}
      {status ? (
        <p role="alert" className="text-destructive border-b px-3 py-2 text-xs">
          {status}
        </p>
      ) : null}
      <CommandList>
        {ready ? (
          <WorkspaceResults query={trimmed} onClose={onClose} onResults={selectBestMatch} />
        ) : null}
        {trimmed ? (
          <CommandGroup heading="Ask or delegate">
            <CommandItem
              value="action:ask"
              onSelect={() =>
                run(() => router.push(`/ask?q=${encodeURIComponent(trimmed)}` as Route))
              }
            >
              <MessageSquareText aria-hidden="true" />
              <span className="truncate">Ask “{trimmed}”</span>
            </CommandItem>
            <CommandItem
              value="action:delegate"
              onSelect={() =>
                run(() => router.push(`/delegate?task=${encodeURIComponent(trimmed)}` as Route))
              }
            >
              <Bot aria-hidden="true" />
              <span className="truncate">Delegate “{trimmed}”</span>
            </CommandItem>
          </CommandGroup>
        ) : null}
        {ready && role && canEditRole(role) && matchesCommand(trimmed, "New page", ["create"]) ? (
          <NewPageAction onClose={onClose} onError={setStatus} />
        ) : null}
        {navItems.length > 0 ? (
          <CommandGroup heading="Navigate">
            {navItems.map((item) => (
              <CommandItem
                key={item.id}
                value={`nav:${item.id}`}
                onSelect={() => run(() => router.push(item.href as Route))}
              >
                <item.icon aria-hidden="true" />
                Go to {item.label}
              </CommandItem>
            ))}
          </CommandGroup>
        ) : null}
        {ownerItems.length > 0 ? (
          <CommandGroup heading="Settings">
            {ownerItems.map((item) => (
              <CommandItem
                key={item.id}
                value={`nav:${item.id}`}
                onSelect={() => run(() => router.push(item.href as Route))}
              >
                <item.icon aria-hidden="true" />
                Go to {item.label}
              </CommandItem>
            ))}
          </CommandGroup>
        ) : null}
        {themeItems.length > 0 ? (
          <CommandGroup heading="Theme">
            {themeItems.map((command) => (
              <CommandItem
                key={command.value}
                value={`theme:${command.value}`}
                onSelect={() => run(() => setTheme(command.value))}
              >
                <command.icon aria-hidden="true" />
                {command.label}
              </CommandItem>
            ))}
          </CommandGroup>
        ) : null}
      </CommandList>
    </Command>
  );
}

function NewPageAction({
  onClose,
  onError,
}: {
  onClose: () => void;
  onError: (message: string | null) => void;
}) {
  const scope = useWorkspaceScope();
  const queryClient = useQueryClient();
  const router = useRouter();
  const [creating, setCreating] = useState(false);

  async function create() {
    if (!scope || creating) return;
    setCreating(true);
    onError(null);
    try {
      const page = await createPage(scope.workspaceId, { title: "", parent_page_id: null });
      void queryClient.invalidateQueries({
        queryKey: queryKeys.pageTrees(scope.userId, scope.workspaceId),
      });
      onClose();
      router.push(`/pages/${page.id}` as Route);
    } catch {
      setCreating(false);
      onError("Couldn't create the page. Check your connection and try again.");
    }
  }

  return (
    <CommandGroup heading="Actions">
      <CommandItem value="action:new-page" disabled={creating} onSelect={() => void create()}>
        <FilePlus aria-hidden="true" />
        {creating ? "Creating page…" : "New page"}
      </CommandItem>
    </CommandGroup>
  );
}

/** Debounced hybrid search shared by the status line and the result list (same query key). */
function usePaletteSearch(query: string) {
  const scope = useWorkspaceScope();
  const debounced = useDebounced(query, SEARCH_DEBOUNCE_MS);
  const enabled = scope !== null && debounced.length >= MIN_SEARCH_CHARS;
  const search = useQuery({
    queryKey: scope
      ? queryKeys.search(
          scope.userId,
          scope.workspaceId,
          `palette-hybrid-${SEARCH_TOP_K}`,
          debounced,
        )
      : ["user", "pending", "search", "palette", debounced],
    queryFn: ({ signal }) => {
      if (!scope) throw new Error("No workspace selected");
      return searchWorkspace(
        scope.workspaceId,
        { query: debounced, mode: "hybrid", topK: SEARCH_TOP_K },
        signal,
      );
    },
    enabled,
    retry: false,
    // Freshly written text becomes searchable seconds later: never serve a cached
    // "no matches" when the palette is reopened.
    staleTime: 0,
  });
  const settled = debounced === query;
  return { scope, search, enabled, settled, debounced };
}

function searchErrorMessage(error: unknown): string {
  if (isApiError(error, "network")) {
    return "Couldn't reach Devasya to search your pages. Check your connection, then choose “Retry search”.";
  }
  if (isApiError(error) && error.code === "retrieval_timeout") {
    return "Search took too long. Choose “Retry search” to try again.";
  }
  if (isApiError(error) && error.code === "semantic_search_unavailable") {
    return "Meaning-based search is unavailable right now. Try different keywords.";
  }
  return "Search failed. Choose “Retry search” to try again.";
}

function WorkspaceSearchStatus({ query }: { query: string }) {
  const { search, enabled, settled, debounced } = usePaletteSearch(query);
  if (query.length < MIN_SEARCH_CHARS) return null;
  let message: string | null = null;
  let tone = "text-muted-foreground";
  if (!settled || (enabled && search.isPending)) {
    message = "Searching your pages…";
  } else if (search.isError) {
    message = searchErrorMessage(search.error);
    tone = "text-destructive";
  } else if (search.data) {
    if (search.data.results.length === 0) {
      message = `No matches in your pages for “${debounced}”.`;
    } else if (!search.data.diagnostics.semantic_available) {
      message =
        "Showing keyword matches only. Meaning-based search is unavailable right now, so results use exact words.";
    }
  }
  return (
    <p
      aria-live="polite"
      data-testid="palette-search-status"
      className={`${tone} border-b px-3 py-2 text-xs ${message ? "" : "sr-only"}`}
    >
      {message}
    </p>
  );
}

function Highlighted({ text, query }: { text: string; query: string }) {
  return (
    <>
      {highlightParts(text, query).map((part, index) =>
        part.match ? (
          <mark
            key={index}
            className="text-foreground rounded-sm bg-yellow-200/60 px-0.5 dark:bg-yellow-500/30"
          >
            {part.text}
          </mark>
        ) : (
          <span key={index}>{part.text}</span>
        ),
      )}
    </>
  );
}

function WorkspaceResults({
  query,
  onClose,
  onResults,
}: {
  query: string;
  onClose: () => void;
  /** Called after a fresh set of results is shown. */
  onResults: () => void;
}) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { scope, search, settled, debounced } = usePaletteSearch(query);

  // Page titles already in the sidebar tree cache; no extra request.
  const titleMatches = useMemo(() => {
    if (!scope || query.length < MIN_SEARCH_CHARS) return [];
    const seen = new Map<string, PageNode>();
    for (const [, nodes] of queryClient.getQueriesData<PageNode[]>({
      queryKey: queryKeys.pageTrees(scope.userId, scope.workspaceId),
    })) {
      if (!Array.isArray(nodes)) continue;
      for (const node of nodes) {
        if (!seen.has(node.id) && node.title && matchesCommand(query, node.title)) {
          seen.set(node.id, node);
        }
      }
    }
    return [...seen.values()].slice(0, MAX_TITLE_MATCHES);
  }, [scope, query, queryClient]);

  const hits: SearchHit[] =
    query.length >= MIN_SEARCH_CHARS && settled && search.data ? search.data.results : [];
  const resultsKey = hits.length > 0 ? `${debounced}:${search.dataUpdatedAt}` : "";

  useEffect(() => {
    if (resultsKey) onResults();
  }, [resultsKey, onResults]);

  if (query.length < MIN_SEARCH_CHARS) return null;

  return (
    <>
      {titleMatches.length > 0 ? (
        <CommandGroup heading="Pages">
          {titleMatches.map((page) => (
            <CommandItem
              key={page.id}
              value={`page:${page.id}`}
              onSelect={() => {
                onClose();
                router.push(`/pages/${page.id}` as Route);
              }}
            >
              <FileText aria-hidden="true" />
              <span className="truncate">
                <Highlighted text={page.title} query={query} />
              </span>
            </CommandItem>
          ))}
        </CommandGroup>
      ) : null}
      {hits.length > 0 ? (
        <CommandGroup heading="In your pages">
          {hits.map((hit) => (
            <CommandItem
              key={hit.block_id}
              value={`result:${hit.block_id}`}
              data-testid="palette-search-result"
              onSelect={() => {
                const href = pageRoute(hit.citation.route);
                if (!href) return;
                onClose();
                router.push(href as Route);
              }}
              className="flex-col items-start gap-0.5"
            >
              <span className="flex w-full min-w-0 items-center gap-2 font-medium">
                <FileText aria-hidden="true" />
                <span className="truncate">{hit.page_title || "Untitled"}</span>
              </span>
              {hit.heading_path.length > 0 ? (
                <span className="text-muted-foreground w-full truncate pl-6 text-xs">
                  {hit.heading_path.join(" › ")}
                </span>
              ) : null}
              <span className="text-muted-foreground line-clamp-2 w-full pl-6 text-xs break-words">
                <Highlighted text={hit.excerpt} query={debounced} />
              </span>
            </CommandItem>
          ))}
        </CommandGroup>
      ) : null}
      {settled && search.isError ? (
        <CommandGroup heading="In your pages">
          <CommandItem value="action:retry-search" onSelect={() => void search.refetch()}>
            <RotateCw aria-hidden="true" />
            Retry search
          </CommandItem>
        </CommandGroup>
      ) : null}
    </>
  );
}
