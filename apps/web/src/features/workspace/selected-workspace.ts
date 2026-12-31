import type { WorkspaceSummary } from "@/lib/api/schemas";

/** Non-sensitive preference: only a workspace id, stored per user. */
const storageKey = (userId: string) => `devasya:selected-workspace:${userId}`;

export function readSelectedWorkspaceId(
  userId: string,
  storage: Storage | undefined,
): string | null {
  try {
    return storage?.getItem(storageKey(userId)) ?? null;
  } catch {
    return null;
  }
}

export function writeSelectedWorkspaceId(
  userId: string,
  workspaceId: string,
  storage: Storage | undefined,
): void {
  try {
    storage?.setItem(storageKey(userId), workspaceId);
  } catch {
    // Storage may be unavailable (private mode); the default workspace is used instead.
  }
}

/** Stored choice if it is still a workspace of this user, else the API's default. */
export function resolveWorkspace(
  workspaces: readonly WorkspaceSummary[],
  defaultId: string,
  storedId: string | null,
): WorkspaceSummary | null {
  return (
    workspaces.find((w) => w.id === storedId) ??
    workspaces.find((w) => w.id === defaultId) ??
    workspaces[0] ??
    null
  );
}
