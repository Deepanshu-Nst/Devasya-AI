import { z } from "zod";

/**
 * Document name convention: `workspace:<workspaceId>:page:<pageId>`.
 * Ids are restricted to a conservative character set so a name can be
 * used safely as a storage key.
 */
const idPart = z.string().regex(/^[A-Za-z0-9_-]{1,64}$/);

export const documentNameSchema = z
  .string()
  .max(200)
  .regex(/^workspace:[A-Za-z0-9_-]{1,64}:page:[A-Za-z0-9_-]{1,64}$/);

export interface DocumentRef {
  workspaceId: string;
  pageId: string;
}

export function parseDocumentName(name: string): DocumentRef {
  const parsed = documentNameSchema.parse(name);
  const [, workspaceId, , pageId] = parsed.split(":");
  return { workspaceId: idPart.parse(workspaceId), pageId: idPart.parse(pageId) };
}

export interface Principal {
  userId: string;
}

/**
 * Verifies a bearer token and returns the authenticated principal.
 * Planned for M2: Supabase JWT verification (signature, issuer, audience,
 * expiry) plus a workspace membership check for the workspaceId in the
 * document name. No implementation exists in M1.
 */
export interface TokenVerifier {
  verify(token: string): Promise<Principal>;
}

export class AuthenticationError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "AuthenticationError";
  }
}

/**
 * Fail-closed connection boundary. With no verifier configured (all of M1)
 * every connection is rejected, including connections without a token.
 * Error messages are deliberately generic and never echo the token.
 */
export async function authenticateConnection(
  params: { token: string; documentName: string },
  verifier: TokenVerifier | null,
): Promise<Principal> {
  if (!documentNameSchema.safeParse(params.documentName).success) {
    throw new AuthenticationError("Invalid document name");
  }
  if (verifier === null) {
    throw new AuthenticationError("Authentication is not enabled");
  }
  if (params.token.length === 0) {
    throw new AuthenticationError("Missing token");
  }
  try {
    return await verifier.verify(params.token);
  } catch {
    throw new AuthenticationError("Invalid token");
  }
}
