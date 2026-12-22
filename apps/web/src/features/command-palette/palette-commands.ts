import {
  Bot,
  CheckSquare,
  FileText,
  Home,
  Inbox,
  MessageSquareText,
  Mic,
  Network,
  Settings,
  ShieldCheck,
  type LucideIcon,
} from "lucide-react";

export interface PaletteNavCommand {
  id: string;
  label: string;
  href: string;
  icon: LucideIcon;
  keywords: string[];
}

/** Destinations offered under "Navigate", in sidebar order. */
export const PALETTE_NAV: readonly PaletteNavCommand[] = [
  { id: "home", label: "Home", href: "/home", icon: Home, keywords: ["start", "today"] },
  {
    id: "capture",
    label: "Capture",
    href: "/inbox",
    icon: Inbox,
    keywords: ["inbox", "note", "quick"],
  },
  { id: "pages", label: "Pages", href: "/pages", icon: FileText, keywords: ["documents", "notes"] },
  {
    id: "ask",
    label: "Ask",
    href: "/ask",
    icon: MessageSquareText,
    keywords: ["question", "answer", "chat"],
  },
  {
    id: "agents",
    label: "Agents",
    href: "/delegate",
    icon: Bot,
    keywords: ["delegate", "task", "run"],
  },
  {
    id: "review",
    label: "Review",
    href: "/review",
    icon: CheckSquare,
    keywords: ["changes", "approve", "changesets"],
  },
  {
    id: "graph",
    label: "Knowledge graph",
    href: "/graph",
    icon: Network,
    keywords: ["entities", "connections"],
  },
  { id: "talk", label: "Talk", href: "/talk", icon: Mic, keywords: ["voice", "speak"] },
  {
    id: "settings",
    label: "Settings",
    href: "/settings",
    icon: Settings,
    keywords: ["preferences", "members", "integrations"],
  },
] as const;

/** Owner-only entries, shown under a "Settings" group. */
export const PALETTE_OWNER_SETTINGS: readonly PaletteNavCommand[] = [
  {
    id: "responsible-ai",
    label: "Responsible AI",
    href: "/responsible-ai",
    icon: ShieldCheck,
    keywords: ["safety", "models", "evaluations"],
  },
] as const;

export const MIN_SEARCH_CHARS = 2;
export const SEARCH_DEBOUNCE_MS = 200;
export const SEARCH_TOP_K = 8;

function normalise(text: string): string {
  return text.toLowerCase().normalize("NFKD");
}

/** True when every word of `query` occurs somewhere in `label` or `keywords`. */
export function matchesCommand(query: string, label: string, keywords: readonly string[] = []) {
  const words = normalise(query).split(/\s+/).filter(Boolean);
  if (words.length === 0) return true;
  const haystack = normalise([label, ...keywords].join(" "));
  return words.every((word) => haystack.includes(word));
}

export interface HighlightPart {
  text: string;
  match: boolean;
}

function escapeRegExp(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/**
 * Splits `text` into plain and matching parts so the words of `query` (2+ characters) can be
 * emphasised. Case-insensitive; never returns empty parts.
 */
export function highlightParts(text: string, query: string): HighlightPart[] {
  const words = Array.from(
    new Set(
      query
        .split(/\s+/)
        .map((w) => w.trim())
        .filter((w) => w.length >= 2),
    ),
  ).sort((a, b) => b.length - a.length);
  if (words.length === 0 || !text) return text ? [{ text, match: false }] : [];
  const pattern = new RegExp(`(${words.map(escapeRegExp).join("|")})`, "gi");
  const parts: HighlightPart[] = [];
  let last = 0;
  for (const found of text.matchAll(pattern)) {
    const start = found.index;
    if (start > last) parts.push({ text: text.slice(last, start), match: false });
    parts.push({ text: found[0], match: true });
    last = start + found[0].length;
  }
  if (last < text.length) parts.push({ text: text.slice(last), match: false });
  return parts;
}
