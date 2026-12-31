import { describe, expect, it } from "vitest";

import type { EditorStatus } from "../editor/types";
import { pageStatus } from "./page-status";

const editor = (sync: EditorStatus["sync"], readOnly = false): EditorStatus => ({
  sync,
  readOnly,
  people: [],
});

describe("pageStatus", () => {
  it("reads Saved once the document is synced and the title is untouched", () => {
    expect(pageStatus({ title: "idle", canEdit: true, editor: editor("synced") })).toEqual({
      label: "Saved",
      tone: "ok",
    });
  });

  it("confirms a saved title even while the document is still connecting", () => {
    expect(pageStatus({ title: "saved", canEdit: true, editor: editor("connecting") }).label).toBe(
      "Saved",
    );
    expect(pageStatus({ title: "saved", canEdit: true, editor: null }).label).toBe("Saved");
  });

  it("shows work in progress from either source", () => {
    expect(pageStatus({ title: "pending", canEdit: true, editor: editor("synced") }).label).toBe(
      "Saving…",
    );
    expect(pageStatus({ title: "saved", canEdit: true, editor: editor("saving") }).label).toBe(
      "Saving…",
    );
    expect(pageStatus({ title: "idle", canEdit: true, editor: editor("connected") }).label).toBe(
      "Connecting…",
    );
  });

  it("puts problems first", () => {
    expect(pageStatus({ title: "saving", canEdit: true, editor: editor("error") }).tone).toBe(
      "error",
    );
    expect(pageStatus({ title: "error", canEdit: true, editor: editor("synced") }).tone).toBe(
      "error",
    );
    expect(pageStatus({ title: "saved", canEdit: true, editor: editor("offline") })).toEqual({
      label: "Offline, changes kept on this device",
      tone: "warn",
    });
  });

  it("says View only for viewers and read-only connections", () => {
    expect(pageStatus({ title: "idle", canEdit: false, editor: editor("synced") }).label).toBe(
      "View only",
    );
    expect(pageStatus({ title: "idle", canEdit: true, editor: editor("synced", true) }).label).toBe(
      "View only",
    );
  });

  it("is empty before anything is known", () => {
    expect(pageStatus({ title: "idle", canEdit: true, editor: null }).label).toBe("");
  });
});
