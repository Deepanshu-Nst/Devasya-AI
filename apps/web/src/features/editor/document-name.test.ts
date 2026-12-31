import { describe, expect, it } from "vitest";
import { buildDocumentName, isValidDocumentName } from "./document-name";

const W = "11111111-1111-4111-8111-111111111111";
const P = "22222222-2222-4222-8222-222222222222";

describe("document name", () => {
  it("accepts the canonical name for the same workspace and page", () => {
    expect(isValidDocumentName(buildDocumentName(W, P), W, P)).toBe(true);
  });

  it("rejects mismatched ids, uppercase, and malformed names", () => {
    const other = "33333333-3333-4333-8333-333333333333";
    expect(isValidDocumentName(buildDocumentName(other, P), W, P)).toBe(false);
    expect(isValidDocumentName(buildDocumentName(W, other), W, P)).toBe(false);
    expect(isValidDocumentName(buildDocumentName(W, P).toUpperCase(), W, P)).toBe(false);
    expect(isValidDocumentName(`${buildDocumentName(W, P)}/x`, W, P)).toBe(false);
    expect(isValidDocumentName("", W, P)).toBe(false);
  });
});
