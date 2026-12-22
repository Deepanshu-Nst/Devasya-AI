"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { Tooltip, TooltipContent, TooltipTrigger } from "@devasya/ui/components/tooltip";
import { cn } from "@devasya/ui/lib/utils";

import { openCommandPalette } from "@/features/command-palette/open-command-palette";

import { useChangesetList } from "../changesets/use-changesets";
import {
  countLabel,
  isNavItemActive,
  PRIMARY_NAV_ITEMS,
  SECONDARY_NAV_ITEMS,
  SETTINGS_NAV_ITEM,
  type NavItem,
} from "./nav-config";

export interface NavListProps {
  collapsed?: boolean;
  onNavigate?: () => void;
}

const ITEM_CLASS =
  "flex h-9 w-full items-center gap-3 rounded-md px-2.5 text-sm font-medium transition-colors focus-visible:ring-ring outline-none focus-visible:ring-2";

/** Pending review count, from the same query the Review page uses. */
function useReviewBadge(): string | null {
  const pending = useChangesetList("awaiting_approval");
  if (!pending.data) return null;
  return countLabel(pending.data.items.length, pending.data.next_cursor !== null);
}

function NavEntry({
  item,
  collapsed,
  onNavigate,
  badge,
  quiet = false,
}: {
  item: NavItem;
  collapsed: boolean;
  onNavigate?: (() => void) | undefined;
  badge?: string | null;
  quiet?: boolean;
}) {
  const pathname = usePathname();
  const active = isNavItemActive(item, pathname);
  const Icon = item.icon;
  const label = badge ? `${item.label}, ${badge} waiting` : item.label;
  const className = cn(
    ITEM_CLASS,
    quiet && "h-8 font-normal",
    collapsed && "justify-center px-0",
    active
      ? "bg-accent-subtle text-accent"
      : "text-muted-foreground hover:bg-muted hover:text-foreground",
  );
  const content = (
    <>
      <span className="relative flex shrink-0">
        <Icon className="size-4" aria-hidden="true" />
        {badge && collapsed ? (
          <span
            aria-hidden="true"
            className="bg-accent absolute -top-1 -right-1 size-2 rounded-full"
          />
        ) : null}
      </span>
      {collapsed ? null : <span className="flex-1 truncate text-left">{item.label}</span>}
      {badge && !collapsed ? (
        <span
          aria-hidden="true"
          data-testid={`nav-badge-${item.id}`}
          className="bg-accent text-accent-foreground rounded-full px-1.5 text-[11px] leading-5 font-semibold"
        >
          {badge}
        </span>
      ) : null}
    </>
  );

  const element =
    item.kind === "link" ? (
      <Link
        href={item.href}
        aria-label={label}
        aria-current={active ? "page" : undefined}
        onClick={onNavigate}
        className={className}
      >
        {content}
      </Link>
    ) : (
      <button
        type="button"
        // Distinct from in-page "Search" buttons; still starts with the visible label.
        aria-label={`${item.label} pages`}
        aria-haspopup="dialog"
        aria-keyshortcuts="Control+K Meta+K"
        onClick={() => {
          onNavigate?.();
          openCommandPalette();
        }}
        className={className}
      >
        {content}
      </button>
    );

  return (
    <li>
      {collapsed ? (
        <Tooltip>
          <TooltipTrigger asChild>{element}</TooltipTrigger>
          <TooltipContent side="right">{item.label}</TooltipContent>
        </Tooltip>
      ) : (
        element
      )}
    </li>
  );
}

export function NavList({ collapsed = false, onNavigate }: NavListProps) {
  const reviewBadge = useReviewBadge();
  return (
    <nav aria-label="Primary" className="flex flex-col gap-3">
      <ul className="flex flex-col gap-0.5">
        {PRIMARY_NAV_ITEMS.map((item) => (
          <NavEntry
            key={item.id}
            item={item}
            collapsed={collapsed}
            onNavigate={onNavigate}
            badge={item.id === "review" ? reviewBadge : null}
          />
        ))}
      </ul>
      <ul aria-label="More" className="flex flex-col gap-0.5">
        {SECONDARY_NAV_ITEMS.map((item) => (
          <NavEntry key={item.id} item={item} collapsed={collapsed} onNavigate={onNavigate} quiet />
        ))}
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
