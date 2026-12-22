import "fake-indexeddb/auto";
import { act, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { PageEditorProps } from "./types";

interface Handlers {
  onStatus?: (d: { status: string }) => void;
  onAuthenticated?: (d: { scope: "read-write" | "readonly" }) => void;
  onSynced?: (d: { state: boolean }) => void;
  onAuthenticationFailed?: (d: { reason: string }) => void;
}

const mocks = vi.hoisted(() => ({
  instances: [] as { handlers: Handlers; destroy: ReturnType<typeof vi.fn>; options: unknown }[],
}));

vi.mock("@hocuspocus/provider", () => ({
  HocuspocusProvider: class {
    awareness = null;
    hasUnsyncedChanges = false;
    destroy = vi.fn();
    constructor(options: Handlers) {
      mocks.instances.push({ handlers: options, destroy: this.destroy, options });
    }
  },
}));

vi.mock("./editor-surface", () => ({
  EditorSurface: ({ editable }: { editable: boolean }) => (
    <div data-testid="surface" data-editable={String(editable)} />
  ),
}));

import { PageEditorImpl } from "./editor-root";

const W = "11111111-1111-4111-8111-111111111111";
const P = "22222222-2222-4222-8222-222222222222";

function props(overrides: Partial<PageEditorProps> = {}): PageEditorProps {
  return {
    workspaceId: W,
    pageId: P,
    documentName: `workspace/${W}/page/${P}`,
    canEdit: true,
    user: { id: "user-1", name: "Ada" },
    collabUrl: "ws://localhost:1234",
    getAccessToken: () => Promise.resolve("test-token"),
    ...overrides,
  };
}

const last = () => mocks.instances[mocks.instances.length - 1]!;

function connect(): void {
  act(() => {
    last().handlers.onStatus?.({ status: "connected" });
    last().handlers.onAuthenticated?.({ scope: "read-write" });
  });
}

describe("PageEditor", () => {
  beforeEach(() => {
    mocks.instances.length = 0;
  });

  it("shows a skeleton and no editor until synced, then an editable editor", async () => {
    render(<PageEditorImpl {...props()} />);
    expect(await screen.findByRole("status")).toHaveAttribute("data-sync-state", "connecting");
    expect(screen.queryByTestId("surface")).toBeNull();
    expect(screen.getByTestId("page-editor")).toHaveAttribute("data-editable", "false");

    connect();
    expect(screen.queryByTestId("surface")).toBeNull();

    act(() => last().handlers.onSynced?.({ state: true }));
    expect(screen.getByRole("status")).toHaveAttribute("data-sync-state", "synced");
    expect(screen.getByTestId("surface")).toHaveAttribute("data-editable", "true");
  });

  it("keeps viewers read-only", async () => {
    render(<PageEditorImpl {...props({ canEdit: false })} />);
    await screen.findByRole("status");
    connect();
    act(() => last().handlers.onSynced?.({ state: true }));
    expect(screen.getByTestId("surface")).toHaveAttribute("data-editable", "false");
  });

  it("turns read-only at once when the server authenticates a readonly scope", async () => {
    const onAccessChange = vi.fn();
    render(<PageEditorImpl {...props({ onAccessChange })} />);
    await screen.findByRole("status");
    connect();
    act(() => last().handlers.onSynced?.({ state: true }));
    expect(screen.getByTestId("surface")).toHaveAttribute("data-editable", "true");

    // Reconnect after a role downgrade: same page props (canEdit still true), new scope.
    act(() => {
      last().handlers.onStatus?.({ status: "disconnected" });
      last().handlers.onStatus?.({ status: "connected" });
      last().handlers.onAuthenticated?.({ scope: "readonly" });
    });
    expect(screen.getByTestId("surface")).toHaveAttribute("data-editable", "false");
    expect(screen.getByTestId("read-only-note")).toHaveTextContent("View only");
    expect(onAccessChange).toHaveBeenCalledWith("readonly");

    // A later read-write authentication (role restored) makes it editable again.
    act(() => last().handlers.onAuthenticated?.({ scope: "read-write" }));
    expect(screen.getByTestId("surface")).toHaveAttribute("data-editable", "true");
  });

  it("reports denied access so the page can refetch", async () => {
    const onAccessChange = vi.fn();
    render(<PageEditorImpl {...props({ onAccessChange })} />);
    await screen.findByRole("status");
    act(() => last().handlers.onAuthenticationFailed?.({ reason: "permission-denied" }));
    expect(onAccessChange).toHaveBeenCalledWith("denied");
  });

  it("shows an inline error on authentication failure", async () => {
    render(<PageEditorImpl {...props()} />);
    await screen.findByRole("status");
    act(() => last().handlers.onAuthenticationFailed?.({ reason: "permission-denied" }));
    expect(screen.getByRole("status")).toHaveAttribute("data-sync-state", "error");
    expect(screen.getByRole("alert")).toHaveTextContent("No access");
  });

  it("rejects a document name that does not match the ids and never connects", () => {
    render(<PageEditorImpl {...props({ documentName: `workspace/${W}/page/${W}` })} />);
    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(mocks.instances).toHaveLength(0);
  });

  it("destroys the provider on unmount", async () => {
    const { unmount } = render(<PageEditorImpl {...props()} />);
    await screen.findByRole("status");
    const { destroy } = last();
    unmount();
    expect(destroy).toHaveBeenCalled();
  });
});
