import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { NAV_ITEMS } from "@/features/shell/nav-config";
import { useUiStore } from "@/stores/ui-store";

import { CommandPalette } from "./command-palette";

const push = vi.fn();
const setTheme = vi.fn();

vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));
vi.mock("next-themes", () => ({ useTheme: () => ({ setTheme }) }));

beforeEach(() => {
  push.mockClear();
  setTheme.mockClear();
  useUiStore.setState({ paletteOpen: false });
});

describe("CommandPalette", () => {
  it("is closed initially", () => {
    render(<CommandPalette />);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("opens on Ctrl+K and lists a command for every nav route", async () => {
    const user = userEvent.setup();
    render(<CommandPalette />);
    await user.keyboard("{Control>}k{/Control}");

    const dialog = await screen.findByRole("dialog");
    for (const item of NAV_ITEMS) {
      expect(
        within(dialog).getByRole("option", { name: `Go to ${item.label}` }),
      ).toBeInTheDocument();
    }
    expect(
      within(dialog).getByRole("option", { name: "Switch to dark theme" }),
    ).toBeInTheDocument();
  });

  it("navigates and closes when a command is chosen", async () => {
    const user = userEvent.setup();
    render(<CommandPalette />);
    await user.keyboard("{Control>}k{/Control}");
    await user.click(await screen.findByRole("option", { name: "Go to Settings" }));

    expect(push).toHaveBeenCalledWith("/settings");
    expect(useUiStore.getState().paletteOpen).toBe(false);
  });

  it("applies a theme command", async () => {
    const user = userEvent.setup();
    render(<CommandPalette />);
    await user.keyboard("{Meta>}k{/Meta}");
    await user.click(await screen.findByRole("option", { name: "Switch to dark theme" }));
    expect(setTheme).toHaveBeenCalledWith("dark");
  });
});
