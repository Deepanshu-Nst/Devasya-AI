import { isApiError } from "@/lib/api/errors";

/** Friendly copy for member and invitation failures. Never includes server detail. */
export function memberErrorMessage(error: unknown): string {
  if (isApiError(error)) {
    if (error.code === "owner_protected") {
      return "Owners can't be changed or removed here.";
    }
    if (error.code === "last_owner") {
      return "A workspace needs at least one owner, so the last owner can't be changed or removed.";
    }
    switch (error.kind) {
      case "forbidden":
        return "Only workspace owners can manage members.";
      case "not-found":
        return "That member or invitation no longer exists. The list was refreshed.";
      case "validation":
        return "Check the e-mail address and try again.";
      case "network":
        return "Can't reach Devasya. Check your connection and try again.";
      default:
        break;
    }
  }
  return "Something went wrong. Please try again.";
}

export function initialsFor(name: string | null, email: string | null): string {
  const source = (name?.trim() || email?.split("@")[0] || "").trim();
  if (!source) return "?";
  const parts = source.split(/[\s._-]+/).filter(Boolean);
  const letters = parts.length > 1 ? [parts[0], parts[parts.length - 1]] : [parts[0]];
  return letters
    .map((part) => part?.[0] ?? "")
    .join("")
    .slice(0, 2)
    .toUpperCase();
}

export const ROLE_LABELS = { owner: "Owner", editor: "Editor", viewer: "Viewer" } as const;

export function formatExpiry(iso: string, now: Date = new Date()): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "unknown";
  const text = date.toLocaleDateString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
  });
  return date.getTime() <= now.getTime() ? `expired ${text}` : `expires ${text}`;
}
