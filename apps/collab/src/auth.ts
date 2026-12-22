import type { DocumentAuthorizer, DocumentGrant } from "./authorization.js";
import { InvalidDocumentNameError, parseDocumentName } from "./document-name.js";
import { AuthenticationError, type TokenVerifier } from "./jwt.js";

export { AuthenticationError } from "./jwt.js";
export type { Principal, TokenVerifier } from "./jwt.js";

export interface AuthDeps {
  /** null with authMode=disabled: every connection is rejected. */
  verifier: TokenVerifier | null;
  authorizer: DocumentAuthorizer | null;
  /** Called with infrastructure errors (database, JWKS) before failing closed. */
  onInternalError?: (error: unknown) => void;
  /** Clock in epoch milliseconds (tests). */
  now?: () => number;
}

/** A grant plus what the live-authorisation layer needs to keep enforcing it. */
export interface AuthenticatedGrant extends DocumentGrant {
  /** Token expiry in epoch milliseconds: the end of the connection lease. */
  expiresAtMs: number;
  /** When the database authorisation was read (taken before the query: conservative). */
  authorizedAtMs: number;
}

/**
 * Fail-closed connection boundary.
 * Order: document name syntax (no I/O) -> token -> JWT verification -> database authorisation.
 * Every failure becomes an AuthenticationError carrying only a category.
 */
export async function authenticateConnection(
  params: { token: string; documentName: string },
  deps: AuthDeps,
): Promise<AuthenticatedGrant> {
  const now = deps.now ?? Date.now;
  let ref;
  try {
    ref = parseDocumentName(params.documentName);
  } catch (error) {
    if (error instanceof InvalidDocumentNameError) {
      throw new AuthenticationError("invalid_document_name");
    }
    throw new AuthenticationError("internal_error");
  }
  if (deps.verifier === null || deps.authorizer === null) {
    throw new AuthenticationError("auth_disabled");
  }
  if (typeof params.token !== "string" || params.token.length === 0) {
    throw new AuthenticationError("missing_token");
  }
  let userId: string;
  let expiresAtMs: number;
  try {
    const principal = await deps.verifier.verify(params.token);
    userId = principal.userId;
    expiresAtMs = principal.exp * 1000;
  } catch (error) {
    if (error instanceof AuthenticationError) {
      if (error.category === "key_unavailable") deps.onInternalError?.(error);
      throw error;
    }
    deps.onInternalError?.(error);
    throw new AuthenticationError("internal_error");
  }
  // The verifier tolerates clock skew; a lease never starts already over.
  if (expiresAtMs <= now()) throw new AuthenticationError("token_expired");
  try {
    const authorizedAtMs = now();
    const grant = await deps.authorizer.authorize(userId, ref);
    if (grant === null) throw new AuthenticationError("not_authorised");
    return { ...grant, expiresAtMs, authorizedAtMs };
  } catch (error) {
    if (error instanceof AuthenticationError) throw error;
    deps.onInternalError?.(error);
    throw new AuthenticationError("internal_error");
  }
}
