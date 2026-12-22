export const OFFLINE_DB_PREFIX = "devasya-doc:";
const REGISTRY_KEY = "devasya-doc-registry";
const DELETE_TIMEOUT_MS = 2000;

export function offlineDbName(userId: string, workspaceId: string, pageId: string): string {
  for (const part of [userId, workspaceId, pageId]) {
    if (part.length === 0 || part.includes(":")) throw new Error("Invalid offline cache key part");
  }
  return `${OFFLINE_DB_PREFIX}${userId}:${workspaceId}:${pageId}`;
}

function readRegistry(): string[] {
  try {
    const raw = window.localStorage.getItem(REGISTRY_KEY);
    const parsed: unknown = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed)
      ? parsed.filter((v): v is string => typeof v === "string" && v.startsWith(OFFLINE_DB_PREFIX))
      : [];
  } catch {
    return [];
  }
}

function writeRegistry(names: string[]): void {
  try {
    if (names.length === 0) window.localStorage.removeItem(REGISTRY_KEY);
    else window.localStorage.setItem(REGISTRY_KEY, JSON.stringify(names));
  } catch {
    // Storage unavailable: indexedDB.databases() remains the primary source.
  }
}

/** Remember a database name (names only, never content or tokens). */
export function registerOfflineDb(name: string): void {
  if (typeof window === "undefined") return;
  const names = readRegistry();
  if (!names.includes(name)) writeRegistry([...names, name]);
}

function deleteDatabase(name: string): Promise<void> {
  return new Promise((resolve) => {
    const timer = setTimeout(resolve, DELETE_TIMEOUT_MS);
    const done = (): void => {
      clearTimeout(timer);
      resolve();
    };
    try {
      const request = indexedDB.deleteDatabase(name);
      request.onsuccess = done;
      request.onerror = done;
      // onblocked: an open connection delays deletion until it closes; the timer bounds the wait.
    } catch {
      done();
    }
  });
}

async function listDatabaseNames(): Promise<string[]> {
  if (typeof indexedDB === "undefined") return [];
  const names = new Set(readRegistry());
  if (typeof indexedDB.databases === "function") {
    try {
      for (const info of await indexedDB.databases()) {
        if (info.name) names.add(info.name);
      }
    } catch {
      // Fall back to the registry alone.
    }
  }
  return [...names].filter((n) => n.startsWith(OFFLINE_DB_PREFIX));
}

async function clearMatching(keep: (name: string) => boolean): Promise<void> {
  if (typeof window === "undefined") return;
  const names = await listDatabaseNames();
  const doomed = names.filter((n) => !keep(n));
  await Promise.all(doomed.map(deleteDatabase));
  writeRegistry(names.filter(keep));
}

/** Deletes every `devasya-doc:` IndexedDB database. Called on sign-out and user change. */
export function clearOfflineDocuments(): Promise<void> {
  return clearMatching(() => false);
}

/** Deletes every offline document cache that does not belong to `userId`. */
export function clearOfflineDocumentsExcept(userId: string): Promise<void> {
  const own = `${OFFLINE_DB_PREFIX}${userId}:`;
  return clearMatching((name) => name.startsWith(own));
}
