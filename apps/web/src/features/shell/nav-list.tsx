"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { Tooltip, TooltipContent, TooltipTrigger } from "@devasya/ui/components/tooltip";
import { cn } from "@devasya/ui/lib/utils";

import { useChangesetList } from "../changesets/use-changesets";
import {
  countLabel,
  isNavItemActive,
  PRIMARY_NAV_ITEMS,
  REVIEW_NAV_ITEM,
  SETTINGS_NAV_ITEM,
  type NavItem,
} from "./nav-config";
import { activeIndicator } from "./nav-styles";
import { useOpenConversationListed } from "./recent-conversations";

export interface NavListProps {
  collapsed?: boolean;
  onNavigate?: () => void;
}

const ITEM_CLASS =
  "group relative flex h-8 w-full items-center gap-2.5 rounded-lg px-2.5 text-sm font-medium transition-colors duration-150 focus-visible:ring-ring outline-none focus-visible:ring-2";

/** Pending review count, from the same query the Review page uses. */
export function useReviewBadge(): string | null {
  const pending = useChangesetList("awaiting_approval");
  if (!pending.data) return null;
  return countLabel(pending.data.items.length, pending.data.next_cursor !== null);
}

function NavEntry({
  item,
  collapsed,
  onNavigate,
  badge,
  conversationListed = false,
}: {
  item: NavItem;
  collapsed: boolean;
  onNavigate?: (() => void) | undefined;
  badge?: string | null;
  /** The open conversation has a row under "Recent", which is then the selected entry. */
  conversationListed?: boolean;
}) {
  const pathname = usePathname();
  const active = isNavItemActive(item, pathname, { conversationListed });
  const Icon = item.icon;
  const label = badge ? `${item.label}, ${badge} waiting` : item.label;
  const element = (
    <Link
      href={item.href}
      aria-label={label}
      aria-current={active ? "page" : undefined}
      onClick={onNavigate}
      data-testid={`nav-${item.id}`}
      className={cn(
        ITEM_CLASS,
        collapsed && "justify-center px-0",
        active
          ? cn("bg-sidebar-accent text-foreground shadow-xs", activeIndicator())
          : "text-sidebar-foreground/80 hover:bg-sidebar-accent/60 hover:text-foreground",
      )}
    >
      <span className="relative flex shrink-0">
        <Icon
          className={cn(
            "size-4 transition-[color,transform] duration-200",
            active
              ? "text-accent"
              : "text-muted-foreground group-hover:text-foreground group-hover:scale-110",
          )}
          strokeWidth={active ? 2.1 : 1.85}
          aria-hidden="true"
        />
        {badge && collapsed ? (
          <span
            aria-hidden="true"
            className="bg-brand-gradient ring-sidebar absolute -top-1 -right-1 size-2 rounded-full ring-2"
          />
        ) : null}
      </span>
      {collapsed ? null : <span className="flex-1 truncate text-left">{item.label}</span>}
      {badge && !collapsed ? (
        <span
          aria-hidden="true"
          data-testid={`nav-badge-${item.id}`}
          className="bg-brand-gradient text-on-brand text-2xs animate-pop min-w-5 rounded-full px-1.5 text-center leading-5 font-semibold tabular-nums shadow-xs"
        >
          {badge}
        </span>
      ) : null}
    </Link>
  );

  return (
    <li>
      {collapsed ? (
        <Tooltip>
          <TooltipTrigger asChild>{element}</TooltipTrigger>
          <TooltipContent side="right">{label}</TooltipContent>
        </Tooltip>
      ) : (
        element
      )}
    </li>
  );
}

export function NavList({ collapsed = false, onNavigate }: NavListProps) {
  const reviewBadge = useReviewBadge();
  const pathname = usePathname();
  // Also shown on the Review page itself, so the current place is always selected.
  const onReview = isNavItemActive(REVIEW_NAV_ITEM, pathname);
  // "Recent" is hidden in the collapsed sidebar, so Conversations stands in for the open one.
  const listed = useOpenConversationListed(pathname);
  const conversationListed = !collapsed && listed;
  return (
    <nav aria-label="Primary" className="flex flex-col">
      <ul className="flex flex-col gap-0.5">
        {PRIMARY_NAV_ITEMS.map((item) => (
          <NavEntry
            key={item.id}
            item={item}
            collapsed={collapsed}
            onNavigate={onNavigate}
            conversationListed={conversationListed}
          />
        ))}
        {/* Review is a destination only while something waits for approval (or is open). */}
        {reviewBadge || onReview ? (
          <NavEntry
            item={REVIEW_NAV_ITEM}
            collapsed={collapsed}
            onNavigate={onNavigate}
            badge={reviewBadge}
          />
        ) : null}
      </ul>
    </nav>
  );
}

/** Settings, pinned to the bottom of the sidebar and the mobile sheet. */
export function SettingsNavLink({ collapsed = false, onNavigate }: NavListProps) {
  return (
    <ul aria-label="Settings" className="flex flex-col">
      <NavEntry item={SETTINGS_NAV_ITEM} collapsed={collapsed} onNavigate={onNavigate} />
    </ul>
  );
}
