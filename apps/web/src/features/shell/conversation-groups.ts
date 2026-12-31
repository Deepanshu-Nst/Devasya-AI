/**
 * Chronological groups for the sidebar's conversation history, ChatGPT style. A conversation
 * goes by its last activity (`updated_at`, falling back to `created_at`), compared by local
 * calendar day. Order inside a group is kept as given (the list is newest first).
 */
export const CONVERSATION_GROUP_LABELS = [
  "Today",
  "Yesterday",
  "Previous 7 days",
  "Previous 30 days",
  "Older",
] as const;

export type ConversationGroupLabel = (typeof CONVERSATION_GROUP_LABELS)[number];

export interface ConversationGroup<T> {
  label: ConversationGroupLabel;
  items: T[];
}

interface Dated {
  updated_at?: string | null;
  created_at?: string | null;
}

const DAY_MS = 86_400_000;

function startOfDay(time: number): number {
  const date = new Date(time);
  date.setHours(0, 0, 0, 0);
  return date.getTime();
}

/** Whole calendar days between `time` and `now` (0 = today); null when the date is unusable. */
function daysAgo(value: string | null | undefined, now: number): number | null {
  if (!value) return null;
  const time = Date.parse(value);
  if (Number.isNaN(time)) return null;
  // Round: a DST change makes a calendar day 23 or 25 hours long.
  return Math.round((startOfDay(now) - startOfDay(time)) / DAY_MS);
}

export function conversationGroupLabel(item: Dated, now: number): ConversationGroupLabel {
  const days = daysAgo(item.updated_at ?? item.created_at, now);
  if (days === null) return "Older";
  if (days <= 0) return "Today"; // also clock skew: a time slightly in the future
  if (days === 1) return "Yesterday";
  if (days <= 7) return "Previous 7 days";
  if (days <= 30) return "Previous 30 days";
  return "Older";
}

/** Non-empty groups in display order (Today first). */
export function groupConversationsByDate<T extends Dated>(
  items: readonly T[],
  now: number,
): ConversationGroup<T>[] {
  const byLabel = new Map<ConversationGroupLabel, T[]>();
  for (const item of items) {
    const label = conversationGroupLabel(item, now);
    const list = byLabel.get(label);
    if (list) list.push(item);
    else byLabel.set(label, [item]);
  }
  return CONVERSATION_GROUP_LABELS.flatMap((label) => {
    const groupItems = byLabel.get(label);
    return groupItems ? [{ label, items: groupItems }] : [];
  });
}
