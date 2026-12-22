import { describe, expect, it } from "vitest";

import { ApiError } from "@/lib/api/errors";

import { formatExpiry, initialsFor, memberErrorMessage } from "./messages";

describe("memberErrorMessage", () => {
  it("maps contract error codes to friendly copy", () => {
    expect(
      memberErrorMessage(new ApiError("x", "conflict", { status: 409, code: "owner_protected" })),
    ).toMatch(/Owners can't/);
    expect(
      memberErrorMessage(new ApiError("x", "conflict", { status: 409, code: "last_owner" })),
    ).toMatch(/at least one owner/);
    expect(memberErrorMessage(new ApiError("x", "forbidden", { status: 403 }))).toMatch(
      /Only workspace owners/,
    );
    expect(memberErrorMessage(new Error("boom"))).toBe("Something went wrong. Please try again.");
  });
});

describe("initialsFor", () => {
  it("uses name, then e-mail", () => {
    expect(initialsFor("Alice Tester", null)).toBe("AT");
    expect(initialsFor(null, "bob.x@example.test")).toBe("BX");
    expect(initialsFor(null, null)).toBe("?");
  });
});

describe("formatExpiry", () => {
  it("distinguishes future and past", () => {
    const now = new Date("2030-01-10T00:00:00Z");
    expect(formatExpiry("2030-01-20T00:00:00Z", now)).toMatch(/^expires /);
    expect(formatExpiry("2030-01-01T00:00:00Z", now)).toMatch(/^expired /);
    expect(formatExpiry("nope", now)).toBe("unknown");
  });
});
