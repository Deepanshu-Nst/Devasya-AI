import { createRemoteJWKSet, errors, jwtVerify, type JWTPayload, type JWTVerifyGetKey } from "jose";
import type { SupabaseConfig } from "./config.js";
import { UUID_PATTERN } from "./document-name.js";

export type RejectionCategory =
  | "missing_token"
  | "malformed_token"
  | "invalid_signature"
  | "token_expired"
  | "invalid_claims"
  | "forbidden_identity"
  | "key_unavailable"
  | "invalid_document_name"
  | "not_authorised"
  | "origin_not_allowed"
  | "auth_disabled"
  | "internal_error";

/** Carries only a category for logs. The message is deliberately generic and empty. */
export class AuthenticationError extends Error {
  readonly category: RejectionCategory;
  /** Sent to the client by Hocuspocus as the permission-denied reason. */
  readonly reason = "permission-denied";
  constructor(category: RejectionCategory) {
    super("");
    this.name = "AuthenticationError";
    this.category = category;
  }
}

export interface Principal {
  userId: string;
  /** Token expiry (`exp`) in seconds since the epoch. The connection lease ends here. */
  exp: number;
}

export interface TokenVerifier {
  verify(token: string): Promise<Principal>;
}

export interface JwtVerifierOptions {
  /** Injectable key resolver (tests). Defaults to a cached remote JWKS. */
  keyResolver?: JWTVerifyGetKey;
  clockToleranceSeconds?: number;
  now?: () => Date;
}

const MAX_TOKEN_LENGTH = 8192;
const LEEWAY_SECONDS = 10;

export function createJwtVerifier(
  config: SupabaseConfig,
  options: JwtVerifierOptions = {},
): TokenVerifier {
  const leeway = Math.min(options.clockToleranceSeconds ?? LEEWAY_SECONDS, LEEWAY_SECONDS);
  const algorithms = [...config.algorithms];
  const legacySecret =
    config.legacySecret === undefined ? null : new TextEncoder().encode(config.legacySecret);
  if (legacySecret !== null && !algorithms.includes("HS256")) algorithms.push("HS256");

  const remote: JWTVerifyGetKey =
    options.keyResolver ??
    createRemoteJWKSet(new URL(config.jwksUrl), {
      cacheMaxAge: 10 * 60 * 1000,
      cooldownDuration: 30 * 1000,
      timeoutDuration: 5000,
    });

  const getKey: JWTVerifyGetKey = (header, token) => {
    if (header.alg === "HS256") {
      if (legacySecret === null) return Promise.reject(new errors.JOSEAlgNotAllowed());
      return Promise.resolve(legacySecret);
    }
    if (typeof header.kid !== "string" || header.kid.length === 0) {
      return Promise.reject(new errors.JWTInvalid("kid required"));
    }
    return remote(header, token);
  };

  return {
    async verify(token: string): Promise<Principal> {
      if (token.length === 0) throw new AuthenticationError("missing_token");
      if (token.length > MAX_TOKEN_LENGTH) throw new AuthenticationError("malformed_token");
      let payload: JWTPayload;
      try {
        const result = await jwtVerify(token, getKey, {
          issuer: config.issuer,
          audience: config.audience,
          algorithms,
          clockTolerance: leeway,
          requiredClaims: ["exp", "sub"],
          ...(options.now === undefined ? {} : { currentDate: options.now() }),
        });
        payload = result.payload;
      } catch (error) {
        throw new AuthenticationError(categorise(error));
      }
      const userId = validateClaims(payload, options.now?.() ?? new Date(), leeway);
      const exp = payload.exp;
      if (typeof exp !== "number" || !Number.isFinite(exp)) {
        throw new AuthenticationError("invalid_claims");
      }
      return { userId, exp };
    },
  };
}

function categorise(error: unknown): RejectionCategory {
  if (error instanceof errors.JWTExpired) return "token_expired";
  if (error instanceof errors.JWSSignatureVerificationFailed) return "invalid_signature";
  if (error instanceof errors.JWTClaimValidationFailed) return "invalid_claims";
  if (error instanceof errors.JWKSNoMatchingKey || error instanceof errors.JOSEAlgNotAllowed) {
    return "invalid_signature";
  }
  if (
    error instanceof errors.JWKSTimeout ||
    error instanceof errors.JWKSInvalid ||
    error instanceof errors.JOSENotSupported
  ) {
    return "key_unavailable";
  }
  if (error instanceof errors.JWSInvalid || error instanceof errors.JWTInvalid) {
    return "malformed_token";
  }
  return "key_unavailable";
}

function validateClaims(payload: JWTPayload, now: Date, leeway: number): string {
  const { sub, role, iat } = payload;
  if (typeof sub !== "string" || !UUID_PATTERN.test(sub)) {
    throw new AuthenticationError("invalid_claims");
  }
  if (role !== "authenticated") throw new AuthenticationError("forbidden_identity");
  if (payload["is_anonymous"] === true) throw new AuthenticationError("forbidden_identity");
  if (iat !== undefined) {
    if (typeof iat !== "number" || iat > now.getTime() / 1000 + leeway) {
      throw new AuthenticationError("invalid_claims");
    }
  }
  return sub;
}
