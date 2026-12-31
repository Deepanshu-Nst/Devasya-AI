export const SIGN_IN_ERRORS: Record<string, string> = {
  access_denied: "Sign-in was cancelled or not allowed. Please try again.",
  missing_code: "The sign-in response was incomplete. Please try again.",
  exchange_failed: "We could not complete sign-in. Please try again.",
  config: "Sign-in is not configured for this environment.",
};

export const SIGN_IN_NOTICES: Record<string, string> = {
  "session-expired": "Your session has expired. Please sign in again.",
};

export function signInErrorMessage(code: string | undefined): string | null {
  if (!code) return null;
  return SIGN_IN_ERRORS[code] ?? "Something went wrong while signing in. Please try again.";
}

export function signInNoticeMessage(code: string | undefined): string | null {
  return code ? (SIGN_IN_NOTICES[code] ?? null) : null;
}
