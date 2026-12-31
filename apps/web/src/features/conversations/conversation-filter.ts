import type { ConversationSummary } from "@/lib/api/ask-schemas";

export function conversationTitle(item: Pick<ConversationSummary, "title">): string {
  return item.title.trim() || "Untitled conversation";
}

/** Case-insensitive match of every word of `filter` against the title. */
export function filterConversations<T extends Pick<ConversationSummary, "title">>(
  items: readonly T[],
  filter: string,
): T[] {
  const words = filter.toLowerCase().split(/\s+/).filter(Boolean);
  if (words.length === 0) return [...items];
  return items.filter((item) => {
    const title = conversationTitle(item).toLowerCase();
    return words.every((word) => title.includes(word));
  });
}
