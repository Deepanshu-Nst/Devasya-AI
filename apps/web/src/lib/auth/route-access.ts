/**
 * Paths reachable without a session. Everything else is a protected workspace route.
 * `/invite` is served without a session so the page can move the `#token` fragment (which
 * a server redirect would drop) into sessionStorage before it sends the user to sign in.
 * The page itself requires a session before it calls the API.
 */
export function isPublicPath(pathname: string): boolean {
  return (
    pathname === "/sign-in" ||
    pathname.startsWith("/sign-in/") ||
    pathname === "/invite" ||
    pathname === "/auth" ||
    pathname.startsWith("/auth/")
  );
}

export function signInUrlPath(next: string | null, notice?: "session-expired"): string {
  const params = new URLSearchParams();
  if (next && next !== "/") params.set("next", next);
  if (notice) params.set("notice", notice);
  const query = params.toString();
  return query ? `/sign-in?${query}` : "/sign-in";
}
