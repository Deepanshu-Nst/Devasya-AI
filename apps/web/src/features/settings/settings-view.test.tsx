import { render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const scope = vi.hoisted(() => ({ value: { role: "owner" } as { role: string } | null }));
const capabilities = vi.hoisted(() => ({ value: {} as Record<string, unknown> }));

vi.mock("../workspace/use-workspace", () => ({ useWorkspaceScope: () => scope.value }));
vi.mock("../workspace/use-capabilities", () => ({ useCapabilities: () => capabilities.value }));
vi.mock("@/features/shell/api-status", () => ({
  ApiStatus: () => <div data-testid="api-status">API reachable</div>,
}));
vi.mock("./theme-setting", () => ({ ThemeSetting: () => <div>theme</div> }));

import { SettingsView } from "./settings-view";

const on = { available: true, reason: null, code: null, setup: null };
const off = {
  available: false,
  reason: "Voice isn't set up on this server.",
  code: "voice_not_configured",
  setup: "Set VOICE_ENABLED=true",
};

beforeEach(() => {
  scope.value = { role: "owner" };
  capabilities.value = {
    isPending: false,
    isError: false,
    data: { ask: on, delegate: on, capture: on, voice: off, semantic_search: on, mcp_server: on },
  };
});

describe("SettingsView", () => {
  it("shows General, Members and sharing, Connected apps, and a collapsed Advanced section", () => {
    render(<SettingsView />);
    expect(screen.getByRole("heading", { level: 1, name: "Settings" })).toBeInTheDocument();
    for (const name of ["General", "Members and sharing", "Connected apps"]) {
      expect(screen.getByRole("heading", { name })).toBeInTheDocument();
    }
    expect(screen.getByRole("link", { name: "Manage connected apps" })).toHaveAttribute(
      "href",
      "/settings/integrations",
    );
    const advanced = screen.getByTestId("settings-advanced");
    expect(advanced.tagName).toBe("DETAILS");
    expect(advanced).not.toHaveAttribute("open");
    expect(document.body.textContent).not.toMatch(/\bMCP\b|\bagent|\bM[1-9]\b|planned/i);
  });

  it("puts capabilities with reasons and setup hints, the API status and tools under Advanced", () => {
    render(<SettingsView />);
    const advanced = within(screen.getByTestId("settings-advanced"));
    expect(advanced.getByTestId("capability-voice")).toHaveTextContent(
      "Voice isn't set up on this server.",
    );
    expect(advanced.getByTestId("capability-setup-voice")).toHaveTextContent(
      "Set VOICE_ENABLED=true",
    );
    expect(advanced.queryByTestId("capability-setup-ask")).toBeNull();
    expect(advanced.getByTestId("api-status")).toBeInTheDocument();
    expect(advanced.getByRole("link", { name: "Knowledge graph" })).toHaveAttribute(
      "href",
      "/graph",
    );
    expect(advanced.getByRole("link", { name: "Open Responsible AI" })).toHaveAttribute(
      "href",
      "/responsible-ai",
    );
    expect(advanced.getByRole("link", { name: "Retrieval evaluation" })).toHaveAttribute(
      "href",
      "/evaluation",
    );
  });

  it("shows Responsible AI to owners only", () => {
    scope.value = { role: "editor" };
    render(<SettingsView />);
    expect(screen.queryByRole("link", { name: /Responsible AI/ })).toBeNull();
  });
});
