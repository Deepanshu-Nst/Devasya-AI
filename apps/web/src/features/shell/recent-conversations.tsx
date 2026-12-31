"use client";

import { MessageSquarePlus } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";

import { Button } from "@devasya/ui/components/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "@devasya/ui/components/tooltip";
import { cn } from "@devasya/ui/lib/utils";

import { useConversationList } from "../ask/use-conversations";
import { activeConversationIdFromPath } from "./nav-config";

export const RECENT_CONVERSATION_LIMIT = 8;

/** Primary action at the top of the sidebar: a fresh chat on Home. */
export function NewConversationButton({
  collapsed = false,
  onNavigate,
}: {
  collapsed?: boolean;
  onNavigate?: (() => void) | undefined;
}) {
  const link = (
    <Button
      asChild
      variant="outline"
      size={collapsed ? "icon" : "sm"}
      className={collapsed ? "self-center" : "justify-start"}
    >
      <Link
        href="/ask"
        onClick={onNavigate}
        aria-label="New conversation"
        data-testid="sidebar-new-conversation"
      >
        <MessageSquarePlus aria-hidden="true" />
        {collapsed ? null : "New conversation"}
      </Link>
    </Button>
  );
  if (!collapsed) return link;
  return (
    <Tooltip>
      <TooltipTrigger asChild>{link}</TooltipTrigger>
      <TooltipContent side="right">New conversation</TooltipContent>
    </Tooltip>
  );
}

/** The conversations listed under "Recent": up to eight, newest first. */
function useRecentConversationItems() {
  const query = useConversationList();
  const items = (query.data?.pages.flatMap((page) => page.items) ?? []).slice(
    0,
    RECENT_CONVERSATION_LIMIT,
  );
  return { query, items };
}

/**
 * Whether the conversation open at `pathname` has a visible row under "Recent" (which is then
 * the selected sidebar entry). False on error, while loading and for older conversations.
 */
export function useOpenConversationListed(pathname: string | null): boolean {
  const activeId = activeConversationIdFromPath(pathname);
  const { query, items } = useRecentConversationItems();
  if (!activeId || query.isError) return false;
  return items.some((item) => item.id === activeId);
}

/** Up to eight recent conversations, newest first, from the conversation list query. */
export function RecentConversations({ onNavigate }: { onNavigate?: (() => void) | undefined }) {
  const pathname = usePathname();
  const activeId = activeConversationIdFromPath(pathname);
  const { query, items } = useRecentConversationItems();

  // Quiet by design: nothing while loading or when empty; one line on error.
  if (query.isError) {
    return (
      <p className="text-muted-foreground px-2.5 text-xs" data-testid="recent-conversations-error">
        Couldn&apos;t load recent conversations.
      </p>
    );
  }
  if (items.length === 0) return null;

  return (
    <nav
      aria-label="Recent conversations"
      data-testid="recent-conversations"
      className="flex min-h-0 flex-1 flex-col gap-1"
    >
      <h2 className="text-muted-foreground px-2.5 text-xs font-medium">Recent</h2>
      <ul className="flex min-h-0 flex-col gap-0.5 overflow-y-auto">
        {items.map((item) => {
          const active = item.id === activeId;
          const title = item.title.trim() || "Untitled conversation";
          return (
            <li key={item.id}>
              <Link
                href={`/ask/${item.id}`}
                onClick={onNavigate}
                aria-current={active ? "page" : undefined}
                data-testid="recent-conversation"
                title={title}
                className={cn(
                  "focus-visible:ring-ring block truncate rounded-md px-2.5 py-1.5 text-sm outline-none focus-visible:ring-2",
                  active
                    ? "bg-accent-subtle text-accent font-medium"
                    : "text-muted-foreground hover:bg-muted hover:text-foreground",
                )}
              >
                {title}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
