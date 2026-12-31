export interface VerifiedUser {
  id: string;
  email: string | null;
  displayName: string | null;
  avatarUrl: string | null;
}

function str(value: unknown): string | null {
  return typeof value === "string" && value.trim() !== "" ? value : null;
}

function isHttpsUrl(value: string | null): value is string {
  if (!value) return false;
  try {
    return new URL(value).protocol === "https:";
  } catch {
    return false;
  }
}

/**
 * Display data from JWT claims that the server has already verified (getClaims).
 * Returns null for anything that is not a regular authenticated user. The profile
 * fields are for display only and are never used for authorisation.
 */
export function userFromClaims(
  claims: Record<string, unknown> | null | undefined,
): VerifiedUser | null {
  if (!claims) return null;
  const id = str(claims.sub);
  if (!id || claims.role !== "authenticated" || claims.is_anonymous === true) return null;
  const meta =
    typeof claims.user_metadata === "object" && claims.user_metadata !== null
      ? (claims.user_metadata as Record<string, unknown>)
      : {};
  const avatar = str(meta.avatar_url) ?? str(meta.picture);
  return {
    id,
    email: str(claims.email),
    displayName: str(meta.full_name) ?? str(meta.name),
    avatarUrl: isHttpsUrl(avatar) ? avatar : null,
  };
}

/** "Ada Lovelace" -> "AL"; falls back to the e-mail's first letter, then "?". */
export function initialsOf(name: string | null, email: string | null): string {
  const source = name?.trim() || email?.trim() || "";
  if (!source) return "?";
  const parts = source.split(/[\s@._-]+/).filter(Boolean);
  const letters = parts.length > 1 ? [parts[0]![0], parts[1]![0]] : [source[0]];
  return letters.join("").toUpperCase();
}
