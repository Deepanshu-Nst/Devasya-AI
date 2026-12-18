import { describe, expect, it } from "vitest";
import {
  AuthenticationError,
  authenticateConnection,
  parseDocumentName,
  type TokenVerifier,
} from "../src/auth.js";

const DOC = "workspace:ws_1:page:pg-2";

describe("authenticateConnection (M1, no verifier)", () => {
  it("rejects with a token", async () => {
    await expect(
      authenticateConnection({ token: "anything", documentName: DOC }, null),
    ).rejects.toThrow(AuthenticationError);
  });

  it("rejects with an empty token", async () => {
    await expect(authenticateConnection({ token: "", documentName: DOC }, null)).rejects.toThrow(
      AuthenticationError,
    );
  });

  it("rejects an invalid document name", async () => {
    await expect(authenticateConnection({ token: "t", documentName: "bad" }, null)).rejects.toThrow(
      "Invalid document name",
    );
  });
});

describe("authenticateConnection with a verifier", () => {
  const verifier: TokenVerifier = {
    verify: (token) =>
      token === "good"
        ? Promise.resolve({ userId: "u1" })
        : Promise.reject(new Error("secret detail")),
  };

  it("accepts a valid token", async () => {
    await expect(
      authenticateConnection({ token: "good", documentName: DOC }, verifier),
    ).resolves.toEqual({
      userId: "u1",
    });
  });

  it("rejects empty and invalid tokens without leaking verifier errors", async () => {
    await expect(
      authenticateConnection({ token: "", documentName: DOC }, verifier),
    ).rejects.toThrow("Missing token");
    await expect(
      authenticateConnection({ token: "bad", documentName: DOC }, verifier),
    ).rejects.toThrow("Invalid token");
  });
});

describe("parseDocumentName", () => {
  it("parses ids", () => {
    expect(parseDocumentName(DOC)).toEqual({ workspaceId: "ws_1", pageId: "pg-2" });
  });

  it.each([
    "",
    "workspace:a",
    "workspace:a:page:",
    "workspace:a:page:b:c",
    "page:a:workspace:b",
    "workspace:a b:page:c",
  ])("rejects %j", (name) => {
    expect(() => parseDocumentName(name)).toThrow();
  });
});
