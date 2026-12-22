import { describe, expect, it } from "vitest";

import { ApiError } from "@/lib/api/errors";

import {
  authFromForm,
  clientConfigExample,
  EMPTY_CONNECTION_FORM,
  integrationErrorMessage,
  mcpServerUrl,
  scopeLabel,
  tokenState,
  validateConnectionForm,
} from "./helpers";

describe("mcpServerUrl", () => {
  it("appends /mcp to the API base without doubling slashes", () => {
    expect(mcpServerUrl("http://localhost:8000")).toBe("http://localhost:8000/mcp");
    expect(mcpServerUrl("https://api.example.com//")).toBe("https://api.example.com/mcp");
  });

  it("builds an example config with a placeholder, never a real token", () => {
    const config = clientConfigExample("http://x/mcp");
    expect(config).toContain("http://x/mcp");
    expect(config).toContain("<your dvs_mcp_ token>");
  });
});

describe("tokens", () => {
  const now = new Date("2026-06-01T00:00:00Z");
  it("derives state", () => {
    expect(tokenState({ revoked_at: null, expires_at: null }, now)).toBe("active");
    expect(tokenState({ revoked_at: "2026-05-01T00:00:00Z", expires_at: null }, now)).toBe(
      "revoked",
    );
    expect(tokenState({ revoked_at: null, expires_at: "2026-05-01T00:00:00Z" }, now)).toBe(
      "expired",
    );
    expect(tokenState({ revoked_at: null, expires_at: "2026-07-01T00:00:00Z" }, now)).toBe(
      "active",
    );
  });

  it("labels scopes", () => {
    expect(scopeLabel(["read"])).toBe("Read only");
    expect(scopeLabel(["read", "propose"])).toBe("Read and propose");
  });
});

describe("validateConnectionForm", () => {
  const valid = { ...EMPTY_CONNECTION_FORM, name: "docs", url: "https://mcp.example.com/mcp" };

  it("accepts a minimal valid form", () => {
    expect(validateConnectionForm(valid)).toEqual({});
  });

  it("rejects bad names, urls and url credentials", () => {
    expect(validateConnectionForm({ ...valid, name: "bad name" }).name).toBeDefined();
    expect(validateConnectionForm({ ...valid, url: "not a url" }).url).toBeDefined();
    expect(validateConnectionForm({ ...valid, url: "ftp://x.test" }).url).toBeDefined();
    expect(validateConnectionForm({ ...valid, url: "https://u:p@x.test/" }).url).toMatch(
      /credentials/,
    );
  });

  it("requires secrets for bearer and header auth and blocks reserved headers", () => {
    expect(validateConnectionForm({ ...valid, authType: "bearer" }).bearerToken).toBeDefined();
    const header = {
      ...valid,
      authType: "header" as const,
      headerName: "Cookie",
      headerValue: "x",
    };
    expect(validateConnectionForm(header).headerName).toMatch(/cannot be used/);
    expect(
      validateConnectionForm({ ...header, headerName: "X-Api-Key", headerValue: "" }).headerValue,
    ).toBeDefined();
    expect(validateConnectionForm({ ...header, headerName: "X-Api-Key" })).toEqual({});
  });

  it("builds the request auth from the form", () => {
    expect(authFromForm(valid)).toEqual({ type: "none" });
    expect(authFromForm({ ...valid, authType: "bearer", bearerToken: " tok " })).toEqual({
      type: "bearer",
      token: "tok",
    });
    expect(
      authFromForm({ ...valid, authType: "header", headerName: "X-Key", headerValue: "v" }),
    ).toEqual({ type: "header", header_name: "X-Key", value: "v" });
  });
});

describe("integrationErrorMessage", () => {
  it("maps codes and never echoes server detail", () => {
    expect(
      integrationErrorMessage(
        new ApiError("secret-detail", "http", { status: 503, code: "encryption_not_configured" }),
      ),
    ).toMatch(/encryption is not configured/);
    expect(
      integrationErrorMessage(new ApiError("secret-detail", "forbidden", { status: 403 })),
    ).not.toContain("secret-detail");
    expect(integrationErrorMessage("x")).toBe("Something went wrong. Please try again.");
  });
});
