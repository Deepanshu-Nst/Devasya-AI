import { createLocalJWKSet, exportJWK, generateKeyPair, SignJWT, type JWK } from "jose";
import type { JWTVerifyGetKey } from "jose";

type PrivateKey = Awaited<ReturnType<typeof generateKeyPair>>["privateKey"];

export const ISSUER = "http://127.0.0.1:54329/auth/v1";

export interface TestKeys {
  kid: string;
  privateKey: PrivateKey;
  resolver: JWTVerifyGetKey;
}

/** Generates an ES256 key pair at test runtime. Nothing is committed or reused. */
export async function createTestKeys(kid = "test-key-1"): Promise<TestKeys> {
  const { publicKey, privateKey } = await generateKeyPair("ES256", { extractable: true });
  const jwk: JWK = { ...(await exportJWK(publicKey)), kid, alg: "ES256", use: "sig" };
  return { kid, privateKey, resolver: createLocalJWKSet({ keys: [jwk] }) };
}

export interface TokenOptions {
  sub: string;
  role?: string;
  issuer?: string;
  audience?: string;
  /** seconds relative to now; default +300 */
  expiresInSeconds?: number;
  extra?: Record<string, unknown>;
  privateKey?: PrivateKey;
  kid?: string | null;
}

export async function signToken(keys: TestKeys, options: TokenOptions): Promise<string> {
  const now = Math.floor(Date.now() / 1000);
  const jwt = new SignJWT({ role: options.role ?? "authenticated", ...options.extra })
    .setProtectedHeader({
      alg: "ES256",
      ...(options.kid === null ? {} : { kid: options.kid ?? keys.kid }),
    })
    .setSubject(options.sub)
    .setIssuer(options.issuer ?? ISSUER)
    .setAudience(options.audience ?? "authenticated")
    .setIssuedAt(now)
    .setExpirationTime(now + (options.expiresInSeconds ?? 300));
  return jwt.sign(options.privateKey ?? keys.privateKey);
}
