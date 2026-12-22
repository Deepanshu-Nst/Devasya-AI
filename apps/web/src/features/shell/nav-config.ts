import {
  Bot,
  CheckCheck,
  FileText,
  Home,
  Inbox,
  MessageSquareText,
  Mic,
  Network,
  Search,
  Settings,
  type LucideIcon,
} from "lucide-react";

export type NavHref =
  | "/home"
  | "/inbox"
  | "/pages"
  | "/ask"
  | "/delegate"
  | "/review"
  | "/graph"
  | "/talk"
  | "/settings";

export interface NavLinkItem {
  kind: "link";
  id: string;
  label: string;
  href: NavHref;
  icon: LucideIcon;
  description: string;
}

/** A nav entry that runs an action instead of navigating (Search opens the ⌘K palette). */
export interface NavActionItem {
  kind: "action";
  id: string;
  label: string;
  action: "open-palette";
  icon: LucideIcon;
  description: string;
}

export type NavItem = NavLinkItem | NavActionItem;

/** The core loop, in the order people use it. */
export const PRIMARY_NAV_ITEMS: readonly NavLinkItem[] = [
  {
    kind: "link",
    id: "home",
    label: "Home",
    href: "/home",
    icon: Home,
    description: "Start here: ask, capture or delegate",
  },
  {
    kind: "link",
    id: "capture",
    label: "Capture",
    href: "/inbox",
    icon: Inbox,
    description: "Quick notes and imported files",
  },
  {
    kind: "link",
    id: "pages",
    label: "Pages",
    href: "/pages",
    icon: FileText,
    description: "Documents and notes",
  },
  {
    kind: "link",
    id: "ask",
    label: "Ask",
    href: "/ask",
    icon: MessageSquareText,
    description: "Ask questions and get cited answers",
  },
  {
    kind: "link",
    id: "agents",
    label: "Agents",
    href: "/delegate",
    icon: Bot,
    description: "Hand a task to an agent and review its proposed changes",
  },
  {
    kind: "link",
    id: "review",
    label: "Review",
    href: "/review",
    icon: CheckCheck,
    description: "Changes waiting for your approval",
  },
] as const;

/** Quieter entry points. */
export const SECONDARY_NAV_ITEMS: readonly NavItem[] = [
  {
    kind: "action",
    id: "search",
    label: "Search",
    action: "open-palette",
    icon: Search,
    description: "Search pages and jump anywhere",
  },
  {
    kind: "link",
    id: "graph",
    label: "Knowledge graph",
    href: "/graph",
    icon: Network,
    description: "Connections between your notes",
  },
  {
    kind: "link",
    id: "talk",
    label: "Talk",
    href: "/talk",
    icon: Mic,
    description: "Speak to your workspace and hear cited answers",
  },
] as const;

/** Pinned to the bottom of the sidebar. */
export const SETTINGS_NAV_ITEM: NavLinkItem = {
  kind: "link",
  id: "settings",
  label: "Settings",
  href: "/settings",
  icon: Settings,
  description: "Appearance, members, integrations and capabilities",
};

/** Every entry, top to bottom. */
export const NAV_ITEMS: readonly NavItem[] = [
  ...PRIMARY_NAV_ITEMS,
  ...SECONDARY_NAV_ITEMS,
  SETTINGS_NAV_ITEM,
];

export function isNavItemActive(item: NavItem, pathname: string): boolean {
  if (item.kind !== "link") return false;
  return pathname === item.href || pathname.startsWith(`${item.href}/`);
}

/** "9+" style label for a count badge; null when there is nothing to show. */
export function countLabel(count: number, hasMore = false): string | null {
  if (count <= 0) return null;
  if (hasMore || count > 9) return "9+";
  return String(count);
}
