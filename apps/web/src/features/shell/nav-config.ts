import {
  Bot,
  CalendarDays,
  MessageSquareText,
  Database,
  FileText,
  Inbox,
  Mic,
  Network,
  Search,
  Settings,
  ShieldCheck,
  type LucideIcon,
} from "lucide-react";

export type NavHref =
  | "/inbox"
  | "/pages"
  | "/databases"
  | "/ask"
  | "/delegate"
  | "/talk"
  | "/search"
  | "/graph"
  | "/brief"
  | "/settings"
  | "/responsible-ai";

export interface NavItem {
  id: string;
  label: string;
  href: NavHref;
  icon: LucideIcon;
  description: string;
}

export const NAV_ITEMS: readonly NavItem[] = [
  {
    id: "inbox",
    label: "Inbox",
    href: "/inbox",
    icon: Inbox,
    description: "Captured items awaiting filing",
  },
  {
    id: "pages",
    label: "Pages",
    href: "/pages",
    icon: FileText,
    description: "Documents and notes",
  },
  {
    id: "databases",
    label: "Databases",
    href: "/databases",
    icon: Database,
    description: "Structured collections",
  },
  {
    id: "ask",
    label: "Ask",
    href: "/ask",
    icon: MessageSquareText,
    description: "Ask questions and get cited answers",
  },
  {
    id: "delegate",
    label: "Delegate",
    href: "/delegate",
    icon: Bot,
    description: "Hand a task to the agent and review its proposed changes",
  },
  {
    id: "talk",
    label: "Talk",
    href: "/talk",
    icon: Mic,
    description: "Speak to your workspace and hear cited answers",
  },
  {
    id: "search",
    label: "Search",
    href: "/search",
    icon: Search,
    description: "Find passages in your workspace",
  },
  {
    id: "graph",
    label: "Knowledge Graph",
    href: "/graph",
    icon: Network,
    description: "Connections between your notes",
  },
  {
    id: "brief",
    label: "Daily Brief",
    href: "/brief",
    icon: CalendarDays,
    description: "What changed and what matters today",
  },
  {
    id: "settings",
    label: "Settings",
    href: "/settings",
    icon: Settings,
    description: "Appearance and preferences",
  },
] as const;

/** Entries shown to workspace owners only (the API hides these routes from everyone else). */
export const OWNER_NAV_ITEMS: readonly NavItem[] = [
  {
    id: "responsible-ai",
    label: "Responsible AI",
    href: "/responsible-ai",
    icon: ShieldCheck,
    description: "Safety signals, model versions and evaluations",
  },
] as const;

export function navItemsForRole(role: "owner" | "editor" | "viewer" | null): readonly NavItem[] {
  if (role !== "owner") return NAV_ITEMS;
  // Owner entries go before Settings, which stays last.
  const settings = NAV_ITEMS.filter((item) => item.id === "settings");
  const rest = NAV_ITEMS.filter((item) => item.id !== "settings");
  return [...rest, ...OWNER_NAV_ITEMS, ...settings];
}

export function isNavItemActive(item: NavItem, pathname: string): boolean {
  return pathname === item.href || pathname.startsWith(`${item.href}/`);
}
