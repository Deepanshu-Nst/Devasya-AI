import {
  CheckCheck,
  FileText,
  Home,
  MessagesSquare,
  Search,
  Settings,
  type LucideIcon,
} from "lucide-react";

export type NavHref = "/ask" | "/conversations" | "/pages" | "/search" | "/review" | "/settings";

export interface NavItem {
  id: string;
  label: string;
  href: NavHref;
  icon: LucideIcon;
  description: string;
}

/** The chat is home: talk to Devasya, then find what it knows and what it changed. */
export const PRIMARY_NAV_ITEMS: readonly NavItem[] = [
  {
    id: "home",
    label: "Home",
    href: "/ask",
    icon: Home,
    description: "Talk to Devasya",
  },
  {
    id: "conversations",
    label: "Conversations",
    href: "/conversations",
    icon: MessagesSquare,
    description: "Every conversation you have had",
  },
  {
    id: "pages",
    label: "Pages",
    href: "/pages",
    icon: FileText,
    description: "Your notes and documents",
  },
  {
    id: "search",
    label: "Search",
    href: "/search",
    icon: Search,
    description: "Find anything in your pages",
  },
] as const;

/** Shown only while changes wait for approval. */
export const REVIEW_NAV_ITEM: NavItem = {
  id: "review",
  label: "Review",
  href: "/review",
  icon: CheckCheck,
  description: "Changes waiting for your approval",
};

/** Pinned to the bottom of the sidebar. */
export const SETTINGS_NAV_ITEM: NavItem = {
  id: "settings",
  label: "Settings",
  href: "/settings",
  icon: Settings,
  description: "Appearance, members and connected apps",
};

/** Every entry, top to bottom (Review only appears while changes wait). */
export const NAV_ITEMS: readonly NavItem[] = [
  ...PRIMARY_NAV_ITEMS,
  REVIEW_NAV_ITEM,
  SETTINGS_NAV_ITEM,
];

const CONVERSATION_PATH = /^\/ask\/([^/?#]+)\/?$/;

/** The conversation id when the pathname is /ask/<id>, otherwise null. */
export function activeConversationIdFromPath(pathname: string | null): string | null {
  return pathname?.match(CONVERSATION_PATH)?.[1] ?? null;
}

/**
 * Whether a nav item is the current place. Exactly one entry in the sidebar is selected:
 * - Home only on the landing (`/ask`), never inside a conversation.
 * - On `/ask/<id>` the conversation's row under "Recent" is selected. When that row is not
 *   shown (older than the recent list, list still loading, or the sidebar is collapsed),
 *   Conversations is selected instead, so the user still sees where they are.
 * - Every other item matches its route and its children.
 */
export function isNavItemActive(
  item: NavItem,
  pathname: string | null,
  { conversationListed = false }: { conversationListed?: boolean } = {},
): boolean {
  if (!pathname) return false;
  if (item.href === "/ask") return pathname === "/ask" || pathname === "/ask/";
  if (item.href === "/conversations" && activeConversationIdFromPath(pathname)) {
    return !conversationListed;
  }
  return pathname === item.href || pathname.startsWith(`${item.href}/`);
}

/** "9+" style label for a count badge; null when there is nothing to show. */
export function countLabel(count: number, hasMore = false): string | null {
  if (count <= 0) return null;
  if (hasMore || count > 9) return "9+";
  return String(count);
}
