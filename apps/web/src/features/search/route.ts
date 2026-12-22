/** Search results open in-app page routes only. */
export function pageRoute(route: string): string | null {
  return route.startsWith("/pages/") && !route.startsWith("//") && !route.includes("\\")
    ? route
    : null;
}
