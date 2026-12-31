import { randomUUID } from "node:crypto";
import { describe, expect, it } from "vitest";
import { formatDocumentName, parseDocumentName } from "../src/document-name.js";

describe("parseDocumentName", () => {
  const ws = randomUUID();
  const pg = randomUUID();

  it("parses the contract format", () => {
    expect(parseDocumentName(`workspace/${ws}/page/${pg}`)).toEqual({
      workspaceId: ws,
      pageId: pg,
    });
    expect(formatDocumentName({ workspaceId: ws, pageId: pg })).toBe(`workspace/${ws}/page/${pg}`);
  });

  it.each([
    "",
    "bad",
    "workspace:ws_1:page:pg-2",
    `workspace/${randomUUID().toUpperCase()}/page/${randomUUID()}`,
    `workspace/${randomUUID()}/page/${randomUUID()}/`,
    `workspace/${randomUUID()}/page/${randomUUID()}/extra`,
    `/workspace/${randomUUID()}/page/${randomUUID()}`,
    `workspace/${randomUUID()}/page/not-a-uuid`,
    `workspace/${randomUUID()}/page/${randomUUID()}\n`,
    `workspace/${randomUUID()}/page/${randomUUID()}%00`,
    `page/${randomUUID()}/workspace/${randomUUID()}`,
  ])("rejects %j", (name) => {
    expect(() => parseDocumentName(name)).toThrow();
  });

  it("rejects non-strings", () => {
    expect(() => parseDocumentName(undefined)).toThrow();
    expect(() => parseDocumentName(12)).toThrow();
  });
});
