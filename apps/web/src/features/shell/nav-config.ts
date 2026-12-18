import {
  CalendarDays,
  Database,
  FileText,
  Inbox,
  Network,
  Search,
  Settings,
  type LucideIcon,
} from "lucide-react";

export type NavHref =
  "/inbox" | "/pages" | "/databases" | "/search" | "/graph" | "/brief" | "/settings";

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
    id: "search",
    label: "Search",
    href: "/search",
    icon: Search,
    description: "Ask and find with citations",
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

export function isNavItemActive(item: NavItem, pathname: string): boolean {
  return pathname === item.href || pathname.startsWith(`${item.href}/`);
}
