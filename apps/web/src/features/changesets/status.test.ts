import { describe, expect, it } from "vitest";

import { ApiError } from "@/lib/api/errors";
import type { ChangesetDetail } from "@/lib/api/changesets-schemas";

import { describeOperation, externalArguments } from "./operations";
import {
  canApprove,
  canReject,
  canUndo,
  changesetErrorMessage,
  explainConflict,
  isDestructive,
  updatedPageId,
} from "./status";

const base = { operation_type: "edit_page", reverted_by_changeset_id: null };

describe("action gating", () => {
  it("approves awaiting or failed changesets only", () => {
    expect(canApprove({ ...base, status: "awaiting_approval" })).toBe(true);
    expect(canApprove({ ...base, status: "failed" })).toBe(true);
    for (const status of ["applied", "rejected", "reverted", "conflicted", "approved"] as const) {
      expect(canApprove({ ...base, status })).toBe(false);
    }
  });

  it("rejects only awaiting changesets", () => {
    expect(canReject({ ...base, status: "awaiting_approval" })).toBe(true);
    expect(canReject({ ...base, status: "failed" })).toBe(false);
  });

  it("undoes applied, not-yet-reverted, non-revert changesets", () => {
    expect(canUndo({ ...base, status: "applied" })).toBe(true);
    expect(canUndo({ ...base, status: "applied", operation_type: "revert" })).toBe(false);
    expect(canUndo({ ...base, status: "applied", reverted_by_changeset_id: "x" })).toBe(false);
    expect(canUndo({ ...base, status: "reverted" })).toBe(false);
  });

  it("flags destructive approvals", () => {
    const diff = (kind: string) => [{ kind, before: null, after: null }];
    const mk = (operation_type: string, kind: string) =>
      ({ operation_type, preview: { diff: diff(kind) } }) as unknown as ChangesetDetail;
    expect(isDestructive(mk("archive_page", "unchanged"))).toBe(true);
    expect(isDestructive(mk("edit_page", "removed"))).toBe(true);
    expect(isDestructive(mk("edit_page", "added"))).toBe(false);
  });

  it("links the updated page only after the change took effect", () => {
    expect(updatedPageId({ page_id: "p", status: "applied" })).toBe("p");
    expect(updatedPageId({ page_id: "p", status: "awaiting_approval" })).toBeNull();
    expect(updatedPageId({ page_id: "p", status: "rejected" })).toBeNull();
  });
});

describe("explainConflict", () => {
  it("explains each conflicting operation", () => {
    const lines = explainConflict({ conflicts: [{ index: 0, block_id: "b", reason: "changed" }] });
    expect(lines).toEqual([
      "Operation 1: a block this change edits was modified after it was proposed.",
    ]);
  });

  it("has a generic explanation and handles no conflict", () => {
    expect(explainConflict({})[0]).toMatch(/changed since/);
    expect(explainConflict(null)).toEqual([]);
  });
});

describe("changesetErrorMessage", () => {
  it("maps codes and kinds", () => {
    expect(
      changesetErrorMessage(new ApiError("x", "conflict", { status: 409, code: "undo_conflict" })),
    ).toMatch(/overwrite later edits/);
    expect(
      changesetErrorMessage(new ApiError("x", "conflict", { status: 409, code: "invalid_state" })),
    ).toMatch(/already decided/);
    expect(changesetErrorMessage(new ApiError("x", "forbidden", { status: 403 }))).toMatch(
      /editors and owners/,
    );
    expect(changesetErrorMessage(new Error("boom"))).toBe(
      "Something went wrong. Please try again.",
    );
  });
});

describe("operations", () => {
  it("describes operations without leaking restore data", () => {
    expect(
      describeOperation({ op: "insert_blocks", position: { at: "end" }, blocks: [{}, {}] }),
    ).toBe("Insert 2 blocks at the end");
    expect(describeOperation({ op: "restore", data: "SECRET-YJS" })).not.toContain("SECRET");
    expect(describeOperation({ op: "rename_page", title: "New" })).toBe('Rename page to "New"');
    expect(describeOperation({ tool: "mcp:x:y", arguments: {} })).toBe(
      "Call external tool mcp:x:y",
    );
  });

  it("shows shortened external arguments", () => {
    expect(externalArguments({ tool: "t", arguments: { a: 1 } })).toBe('{"a":1}');
    expect(externalArguments({ tool: "t", arguments: { a: "x".repeat(900) } })?.endsWith("…")).toBe(
      true,
    );
    expect(externalArguments({ op: "x" })).toBeNull();
  });
});
