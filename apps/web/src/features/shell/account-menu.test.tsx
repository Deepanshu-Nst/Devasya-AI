import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const clearLocalUserData = vi.hoisted(() => vi.fn(async () => undefined));
const session = vi.hoisted(() => ({
  user: {
    id: "u1",
    email: "ada@example.test" as string | null,
    displayName: "Ada Lovelace" as string | null,
    avatarUrl: null as string | null,
  },
}));
const workspaceState = vi.hoisted(() => ({ value: {} as Record<string, unknown> }));

vi.mock("../auth/session-provider", () => ({
  useSession: () => ({ user: session.user, clearLocalUserData }),
}));
vi.mock("../workspace/workspace-provider", () => ({
  useWorkspaceState: () => workspaceState.value,
}));

import { AccountMenu } from "./account-menu";

const ws = (id: string, name: string) => ({ id, name, role: "owner" });

beforeEach(() => {
  vi.clearAllMocks();
  HTMLFormElement.prototype.submit = vi.fn();
  workspaceState.value = {
    status: "ready",
    profile: {
      id: "u1",
      email: "ada@example.test",
      display_name: "Ada Lovelace",
      avatar_url: null,
    },
    workspace: ws("w1", "Ada's workspace"),
    workspaces: [ws("w1", "Ada's workspace"), ws("w2", "Team")],
    selectWorkspace: vi.fn(),
  };
});

describe("AccountMenu", () => {
  it("shows initials on the trigger and the verified identity in the menu", async () => {
    render(<AccountMenu />);
    const trigger = screen.getByRole("button", { name: "Account menu for Ada Lovelace" });
    expect(trigger).toHaveTextContent("AL");
    await userEvent.click(trigger);
    expect(await screen.findByText("ada@example.test")).toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: /Ada's workspace/ })).toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: "Sign out" })).toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: "Settings" })).toHaveAttribute("href", "/settings");
  });

  it("switches workspace", async () => {
    render(<AccountMenu />);
    await userEvent.click(screen.getByRole("button", { name: /Account menu/ }));
    await userEvent.click(await screen.findByRole("menuitem", { name: "Team" }));
    expect(workspaceState.value.selectWorkspace as ReturnType<typeof vi.fn>).toHaveBeenCalledWith(
      "w2",
    );
  });

  it("clears local data before posting to the sign-out route", async () => {
    render(<AccountMenu />);
    await userEvent.click(screen.getByRole("button", { name: /Account menu/ }));
    await userEvent.click(await screen.findByRole("menuitem", { name: "Sign out" }));
    expect(clearLocalUserData).toHaveBeenCalledTimes(1);
    await vi.waitFor(() => expect(HTMLFormElement.prototype.submit).toHaveBeenCalledTimes(1));
    const form = document.querySelector("form");
    expect(form).toHaveAttribute("action", "/auth/sign-out");
    expect(form).toHaveAttribute("method", "post");
  });

  it("falls back to claims data while the workspace is loading and invents nothing", async () => {
    workspaceState.value = { status: "loading" };
    render(<AccountMenu />);
    await userEvent.click(screen.getByRole("button", { name: /Account menu for Ada Lovelace/ }));
    expect(await screen.findByRole("menuitem", { name: "Loading…" })).toBeInTheDocument();
  });

  it("uses the e-mail when there is no display name", () => {
    session.user = {
      id: "u2",
      email: "ben.tester@example.test",
      displayName: null,
      avatarUrl: null,
    };
    workspaceState.value = { status: "loading" };
    render(<AccountMenu />);
    expect(
      screen.getByRole("button", { name: "Account menu for ben.tester@example.test" }),
    ).toHaveTextContent("BT");
  });
});
