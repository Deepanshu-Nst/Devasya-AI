import {
  CheckSquare,
  FileText,
  MessageSquarePlus,
  Search,
  Settings,
  type LucideIcon,
} from "lucide-react";

export interface PaletteNavCommand {
  id: string;
  label: string;
  href: string;
  icon: LucideIcon;
  keywords: string[];
}

/** Starts a fresh chat. Shown under "Actions", next to New page. */
export const PALETTE_NEW_CONVERSATION: PaletteNavCommand = {
  id: "new-conversation",
  label: "New conversation",
  href: "/ask",
  icon: MessageSquarePlus,
  keywords: ["home", "chat", "ask", "start", "question"],
};

/** Destinations offered under "Go to", in sidebar order. */
export const PALETTE_NAV: readonly PaletteNavCommand[] = [
  { id: "pages", label: "Pages", href: "/pages", icon: FileText, keywords: ["documents", "notes"] },
  { id: "search", label: "Search", href: "/search", icon: Search, keywords: ["find", "results"] },
  {
    id: "review",
    label: "Review",
    href: "/review",
    icon: CheckSquare,
    keywords: ["changes", "approve", "pending"],
  },
  {
    id: "settings",
    label: "Settings",
    href: "/settings",
    icon: Settings,
    keywords: ["preferences", "members", "connected apps", "appearance"],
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
