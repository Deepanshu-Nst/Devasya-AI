import { randomUUID } from "node:crypto";
import { SignJWT, generateKeyPair } from "jose";
import { beforeAll, describe, expect, it } from "vitest";
import { loadConfig } from "../src/config.js";
import { AuthenticationError, createJwtVerifier } from "../src/jwt.js";
import { ISSUER, createTestKeys, signToken, type TestKeys } from "./support/jwt.js";

const LEGACY_SECRET = "legacy-test-secret-".padEnd(40, "x");

function supabase(extra: Record<string, string> = {}) {
  const cfg = loadConfig({
    SUPABASE_URL: "http://127.0.0.1:54329",
    COLLAB_DATABASE_URL: "postgres://x",
    ...extra,
  });
  if (cfg.supabase === null) throw new Error("expected supabase config");
  return cfg.supabase;
}

describe("createJwtVerifier", () => {
  let keys: TestKeys;
  const sub = randomUUID();
  const verifier = () => createJwtVerifier(supabase(), { keyResolver: keys.resolver });

  beforeAll(async () => {
    keys = await createTestKeys();
  });

  async function category(token: string, v = verifier()): Promise<string> {
    try {
      await v.verify(token);
    } catch (error) {
      if (error instanceof AuthenticationError) return error.category;
      throw error;
    }
    return "accepted";
  }

  it("accepts a valid token", async () => {
    const result = await verifier().verify(await signToken(keys, { sub }));
    expect(result.userId).toBe(sub);
    expect(result.exp).toBeGreaterThan(Date.now() / 1000);
  });

  it("rejects an invalid signature (different key, same kid)", async () => {
    const other = await generateKeyPair("ES256");
    const token = await signToken(keys, { sub, privateKey: other.privateKey });
    expect(await category(token)).toBe("invalid_signature");
  });

  it("rejects expired tokens beyond the leeway", async () => {
    expect(await category(await signToken(keys, { sub, expiresInSeconds: -60 }))).toBe(
      "token_expired",
    );
  });

  it("rejects wrong issuer and audience", async () => {
    expect(await category(await signToken(keys, { sub, issuer: "http://evil/auth/v1" }))).toBe(
      "invalid_claims",
    );
    expect(await category(await signToken(keys, { sub, audience: "other" }))).toBe(
      "invalid_claims",
    );
  });

  it.each(["service_role", "anon", "admin"])("rejects role %s", async (role) => {
    expect(await category(await signToken(keys, { sub, role }))).toBe("forbidden_identity");
  });

  it("rejects anonymous accounts", async () => {
    expect(await category(await signToken(keys, { sub, extra: { is_anonymous: true } }))).toBe(
      "forbidden_identity",
    );
  });

  it("rejects a non-canonical or missing sub", async () => {
    expect(await category(await signToken(keys, { sub: sub.toUpperCase() }))).toBe(
      "invalid_claims",
    );
    expect(await category(await signToken(keys, { sub: "user-1" }))).toBe("invalid_claims");
  });

  it("rejects a missing kid for asymmetric tokens", async () => {
    expect(await category(await signToken(keys, { sub, kid: null }))).toBe("malformed_token");
  });

  it("rejects iat in the future and nbf in the future", async () => {
    const future = Math.floor(Date.now() / 1000) + 600;
    const iat = await new SignJWT({ role: "authenticated" })
      .setProtectedHeader({ alg: "ES256", kid: keys.kid })
      .setSubject(sub)
      .setIssuer(ISSUER)
      .setAudience("authenticated")
      .setIssuedAt(future)
      .setExpirationTime(future + 300)
      .sign(keys.privateKey);
    expect(await category(iat)).toBe("invalid_claims");
    const nbf = await new SignJWT({ role: "authenticated" })
      .setProtectedHeader({ alg: "ES256", kid: keys.kid })
      .setSubject(sub)
      .setIssuer(ISSUER)
      .setAudience("authenticated")
      .setNotBefore(future)
      .setExpirationTime(future + 300)
      .sign(keys.privateKey);
    expect(await category(nbf)).toBe("invalid_claims");
  });

  it("rejects tokens without exp", async () => {
    const token = await new SignJWT({ role: "authenticated" })
      .setProtectedHeader({ alg: "ES256", kid: keys.kid })
      .setSubject(sub)
      .setIssuer(ISSUER)
      .setAudience("authenticated")
      .sign(keys.privateKey);
    expect(await category(token)).toBe("invalid_claims");
  });

  it("rejects garbage and alg none", async () => {
    expect(await category("not-a-jwt")).toBe("malformed_token");
    const none = `${Buffer.from('{"alg":"none"}').toString("base64url")}.${Buffer.from(
      JSON.stringify({ sub, role: "authenticated" }),
    ).toString("base64url")}.`;
    expect(await category(none)).not.toBe("accepted");
  });

  it("rejects HS256 unless the legacy secret is configured", async () => {
    const hs = await new SignJWT({ role: "authenticated" })
      .setProtectedHeader({ alg: "HS256" })
      .setSubject(sub)
      .setIssuer(ISSUER)
      .setAudience("authenticated")
      .setExpirationTime("5m")
      .sign(new TextEncoder().encode(LEGACY_SECRET));
    expect(await category(hs)).not.toBe("accepted");
    const legacy = createJwtVerifier(supabase({ SUPABASE_JWT_LEGACY_SECRET: LEGACY_SECRET }), {
      keyResolver: keys.resolver,
    });
    expect((await legacy.verify(hs)).userId).toBe(sub);
  });
});
