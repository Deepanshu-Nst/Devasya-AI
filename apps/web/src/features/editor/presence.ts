import { colorForUserId } from "./user-color";

export interface PresenceUser {
  id: string;
  name: string;
  color: string;
}

export interface AwarenessLike {
  clientID: number;
  getStates(): Map<number, Record<string, unknown>>;
}

function parseUser(value: unknown): PresenceUser | null {
  if (typeof value !== "object" || value === null) return null;
  const { id, name, color } = value as Record<string, unknown>;
  if (typeof id !== "string" || id.length === 0) return null;
  return {
    id,
    name: typeof name === "string" && name.length > 0 ? name : "Someone",
    color: typeof color === "string" && color.length > 0 ? color : colorForUserId(id),
  };
}

/** Other connected users: self excluded (by client id and user id), deduped by user id. */
export function derivePresence(awareness: AwarenessLike, selfUserId: string): PresenceUser[] {
  const seen = new Set<string>([selfUserId]);
  const result: PresenceUser[] = [];
  const entries = [...awareness.getStates().entries()].sort(([a], [b]) => a - b);
  for (const [clientId, state] of entries) {
    if (clientId === awareness.clientID) continue;
    const user = parseUser(state["user"]);
    if (!user || seen.has(user.id)) continue;
    seen.add(user.id);
    result.push(user);
  }
  return result;
}
