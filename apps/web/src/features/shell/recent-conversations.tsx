"use client";

import { Search, SquarePen } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useId, useState } from "react";

import { Tooltip, TooltipContent, TooltipTrigger } from "@devasya/ui/components/tooltip";
import { cn } from "@devasya/ui/lib/utils";

import { useConversationList } from "../ask/use-conversations";
import { conversationTitle, filterConversations } from "../conversations/conversation-filter";
import { groupConversationsByDate } from "./conversation-groups";
import { activeConversationIdFromPath } from "./nav-config";
import { SIDEBAR_ROW_ACTIVE, SIDEBAR_ROW_IDLE } from "./nav-styles";

/** Conversations listed in the sidebar without a search: the first page, newest first. */
export const RECENT_CONVERSATION_LIMIT = 30;

/** Primary action at the top of the sidebar: a fresh chat on Home. */
export function NewConversationButton({
  collapsed = false,
  onNavigate,
}: {
  collapsed?: boolean;
  onNavigate?: (() => void) | undefined;
}) {
  const link = (
    <Link
      href="/ask"
      onClick={onNavigate}
      aria-label={collapsed ? "New chat" : undefined}
      data-testid="sidebar-new-conversation"
      className={cn(
        "bg-surface text-foreground hover:bg-surface-muted focus-visible:ring-ring flex items-center rounded-lg border text-sm font-medium shadow-xs transition-colors outline-none focus-visible:ring-2",
        collapsed ? "size-8 justify-center self-center" : "h-9 gap-2.5 px-2.5",
      )}
    >
      <SquarePen className="size-4 shrink-0" strokeWidth={1.75} aria-hidden="true" />
      {collapsed ? null : "New chat"}
    </Link>
  );
  if (!collapsed) return link;
  return (
    <Tooltip>
      <TooltipTrigger asChild>{link}</TooltipTrigger>
      <TooltipContent side="right">New chat</TooltipContent>
    </Tooltip>
  );
}

/** Filters the sidebar's conversation history by title (client-side, loaded items only). */
export function SidebarSearch({
  value,
  onChange,
}: {
  value: string;
  onChange: (value: string) => void;
}) {
  const id = useId();
  return (
    <div className="relative">
      <label htmlFor={id} className="sr-only">
        Search conversations
      </label>
      <Search
        className="text-muted-foreground pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2"
        strokeWidth={1.75}
        aria-hidden="true"
      />
      <input
        id={id}
        type="search"
        value={value}
        onChange={(event) => onChange(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Escape" && value) {
            event.preventDefault();
            onChange("");
          }
        }}
        placeholder="Search chats"
        autoComplete="off"
        data-testid="sidebar-search"
        className="placeholder:text-muted-foreground hover:bg-sidebar-accent/60 focus:bg-surface focus:border-border-strong focus-visible:ring-ring/15 h-8 w-full rounded-lg border border-transparent bg-transparent pr-2 pl-8 text-[0.8125rem] transition-colors outline-none focus-visible:ring-3 focus-visible:outline-none"
      />
    </div>
  );
}

/** All loaded conversations, and the ones listed without a search (the newest thirty). */
function useConversationItems() {
  const query = useConversationList();
  const all = query.data?.pages.flatMap((page) => page.items) ?? [];
  const recent = all.slice(0, RECENT_CONVERSATION_LIMIT);
  return { query, all, recent };
}

/**
 * Whether the conversation open at `pathname` has a row in the sidebar history (which is then
 * the selected sidebar entry). False on error, while loading and for older conversations.
 */
export function useOpenConversationListed(pathname: string | null): boolean {
  const activeId = activeConversationIdFromPath(pathname);
  const { query, recent } = useConversationItems();
  if (!activeId || query.isError) return false;
  return recent.some((item) => item.id === activeId);
}

/**
 * The sidebar's conversation history, grouped by last activity (Today, Yesterday, Previous
 * 7 days, Previous 30 days, Older). With a `filter`, it lists every loaded conversation whose
 * title matches instead of the newest thirty.
 */
export function RecentConversations({
  onNavigate,
  filter = "",
}: {
  onNavigate?: (() => void) | undefined;
  filter?: string;
}) {
  const pathname = usePathname();
  const activeId = activeConversationIdFromPath(pathname);
  const { query, all, recent } = useConversationItems();
  // Fixed for the life of the list; grouping only needs day precision.
  const [now] = useState(() => Date.now());

  // Quiet by design: nothing while loading or when empty; one line on error.
  if (query.isError) {
    return (
      <p className="text-muted-foreground px-2.5 text-xs" data-testid="recent-conversations-error">
        Couldn&apos;t load recent conversations.
      </p>
    );
  }
  if (all.length === 0) return null;

  const searching = filter.trim() !== "";
  const items = searching ? filterConversations(all, filter) : recent;
  // Only a row the unfiltered list would show is "the" selected entry (see isNavItemActive).
  const listedActiveId = activeId && recent.some((item) => item.id === activeId) ? activeId : null;
  const groups = groupConversationsByDate(items, now);

  return (
    <nav
      aria-label="Recent conversations"
      data-testid="recent-conversations"
      className="flex min-h-0 flex-1 flex-col overflow-y-auto pb-2"
    >
      {items.length === 0 ? (
        <p className="text-muted-foreground px-2.5 py-1 text-xs" data-testid="sidebar-search-empty">
          No chats match “{filter.trim()}”.
        </p>
      ) : null}
      {groups.map((group) => (
        <section key={group.label} className="flex flex-col gap-px pb-3">
          <h2 className="text-muted-foreground px-2.5 pt-1 pb-1 text-xs font-medium">
            {group.label}
          </h2>
          <ul className="flex flex-col gap-px">
            {group.items.map((item) => {
              const active = item.id === listedActiveId;
              const title = conversationTitle(item);
              return (
                <li key={item.id}>
                  <Link
                    href={`/ask/${item.id}`}
                    onClick={onNavigate}
                    aria-current={active ? "page" : undefined}
                    data-testid="recent-conversation"
                    title={title}
                    className={cn(
                      "focus-visible:ring-ring block h-8 truncate rounded-lg px-2.5 text-[0.8125rem] leading-8 transition-colors duration-150 outline-none focus-visible:ring-2 focus-visible:ring-inset",
                      active ? SIDEBAR_ROW_ACTIVE : SIDEBAR_ROW_IDLE,
                    )}
                  >
                    {title}
                  </Link>
                </li>
              );
            })}
          </ul>
        </section>
      ))}
    </nav>
  );
}
