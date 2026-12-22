/** Where signed-in users land when no (valid) `next` path was supplied. */
export const DEFAULT_NEXT_PATH = "/inbox";

const MAX_LENGTH = 2048;
const MAX_DECODE_ROUNDS = 4;
const CONTROL_CHARS = /[\u0000-\u001f\u007f]/;
const BASE = "http://devasya.invalid";

function hasSafeShape(value: string): boolean {
  return (
    value.startsWith("/") &&
    !value.startsWith("//") &&
    !value.includes("\\") &&
    !CONTROL_CHARS.test(value)
  );
}

/**
 * Validate a post-login redirect target. Only same-origin relative paths are
 * accepted. The value is checked as given and after every percent-decoding round,
 * so `%2f%2fevil.com`, `/%5Cevil.com` and double-encoded variants are rejected.
 * Returns `fallback` for anything else, including the auth pages themselves
 * (which would loop).
 */
export function safeNextPath(
  raw: string | null | undefined,
  fallback: string = DEFAULT_NEXT_PATH,
): string {
  if (!raw || raw.length > MAX_LENGTH) return fallback;

  let candidate = raw;
  for (let round = 0; round <= MAX_DECODE_ROUNDS; round += 1) {
    if (!hasSafeShape(candidate)) return fallback;
    let decoded: string;
    try {
      decoded = decodeURIComponent(candidate);
    } catch {
      break; // malformed escape: browsers will not decode it further either
    }
    if (decoded === candidate) break;
    if (round === MAX_DECODE_ROUNDS) return fallback; // suspiciously deep encoding
    candidate = decoded;
  }

  let parsed: URL;
  try {
    parsed = new URL(raw, BASE);
  } catch {
    return fallback;
  }
  if (parsed.origin !== BASE) return fallback;
  if (parsed.pathname === "/sign-in" || parsed.pathname.startsWith("/auth/")) return fallback;
  return `${parsed.pathname}${parsed.search}${parsed.hash}`;
}
