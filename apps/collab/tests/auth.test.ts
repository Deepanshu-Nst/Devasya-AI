import { randomUUID } from "node:crypto";
import { describe, expect, it, vi } from "vitest";
import { AuthenticationError, authenticateConnection, type TokenVerifier } from "../src/auth.js";
import type { DocumentRef } from "../src/document-name.js";
import type { DocumentAuthorizer } from "../src/authorization.js";

const user = randomUUID();
const DOC = `workspace/${randomUUID()}/page/${randomUUID()}`;

const verifier: TokenVerifier = {
  verify: (token) =>
    token === "good"
      ? Promise.resolve({ userId: user, exp: Math.floor(Date.now() / 1000) + 300 })
      : Promise.reject(new Error("secret detail")),
};

function authorizer(result: "ok" | "deny" | "throw"): DocumentAuthorizer & { calls: number } {
  const self = {
    calls: 0,
    authorize: (userId: string, ref: DocumentRef) => {
      self.calls += 1;
      if (result === "throw") return Promise.reject(new Error("db down"));
      if (result === "deny") return Promise.resolve(null);
      return Promise.resolve({ userId, ...ref, role: "editor" as const });
    },
  };
  return self;
}

async function category(promise: Promise<unknown>): Promise<string> {
  try {
    await promise;
  } catch (error) {
    if (error instanceof AuthenticationError) {
      expect(error.message).toBe("");
      return error.category;
    }
    throw error;
  }
  throw new Error("expected rejection");
}

describe("authenticateConnection", () => {
  it("rejects when auth is disabled", async () => {
    expect(
      await category(
        authenticateConnection(
          { token: "good", documentName: DOC },
          { verifier: null, authorizer: null },
        ),
      ),
    ).toBe("auth_disabled");
  });

  it("rejects a malformed name before touching the verifier or the database", async () => {
    const az = authorizer("ok");
    let verifyCalls = 0;
    const spied: TokenVerifier = {
      verify: (t) => {
        verifyCalls += 1;
        return verifier.verify(t);
      },
    };
    expect(
      await category(
        authenticateConnection(
          { token: "good", documentName: "bad" },
          { verifier: spied, authorizer: az },
        ),
      ),
    ).toBe("invalid_document_name");
    expect(verifyCalls).toBe(0);
    expect(az.calls).toBe(0);
  });

  it("rejects an empty token", async () => {
    expect(
      await category(
        authenticateConnection(
          { token: "", documentName: DOC },
          { verifier, authorizer: authorizer("ok") },
        ),
      ),
    ).toBe("missing_token");
  });

  it("does not leak verifier errors and reports them as internal", async () => {
    const onInternalError = vi.fn();
    expect(
      await category(
        authenticateConnection(
          { token: "bad", documentName: DOC },
          { verifier, authorizer: authorizer("ok"), onInternalError },
        ),
      ),
    ).toBe("internal_error");
    expect(onInternalError).toHaveBeenCalledOnce();
  });

  it("returns the grant for an authorised user", async () => {
    const grant = await authenticateConnection(
      { token: "good", documentName: DOC },
      { verifier, authorizer: authorizer("ok") },
    );
    expect(grant).toMatchObject({ userId: user, role: "editor" });
    expect(grant.expiresAtMs).toBeGreaterThan(Date.now());
    expect(grant.authorizedAtMs).toBeLessThanOrEqual(Date.now());
  });

  it("refuses a token whose lease would already be over, without touching the database", async () => {
    const expired: TokenVerifier = {
      verify: () => Promise.resolve({ userId: user, exp: Math.floor(Date.now() / 1000) - 3 }),
    };
    const az = authorizer("ok");
    expect(
      await category(
        authenticateConnection(
          { token: "good", documentName: DOC },
          { verifier: expired, authorizer: az },
        ),
      ),
    ).toBe("token_expired");
    expect(az.calls).toBe(0);
  });

  it("denies when the authorizer returns null", async () => {
    expect(
      await category(
        authenticateConnection(
          { token: "good", documentName: DOC },
          { verifier, authorizer: authorizer("deny") },
        ),
      ),
    ).toBe("not_authorised");
  });

  it("fails closed on database errors", async () => {
    const onInternalError = vi.fn();
    expect(
      await category(
        authenticateConnection(
          { token: "good", documentName: DOC },
          { verifier, authorizer: authorizer("throw"), onInternalError },
        ),
      ),
    ).toBe("internal_error");
    expect(onInternalError).toHaveBeenCalledOnce();
  });
});
