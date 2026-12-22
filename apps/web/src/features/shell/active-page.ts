const PAGE_PATH = /^\/pages\/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\/?$/i;

/** The page id when the pathname is /pages/<uuid>, otherwise null. */
export function activePageIdFromPath(pathname: string | null): string | null {
  return pathname?.match(PAGE_PATH)?.[1]?.toLowerCase() ?? null;
}
