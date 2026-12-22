import { expect, test } from "@playwright/test";

import { signInAs } from "./support/auth";

const ROUTES = [
  { href: "/inbox", label: "Inbox", heading: "Inbox" },
  { href: "/pages", label: "Pages", heading: "Pages" },
  { href: "/databases", label: "Databases", heading: "Databases" },
  { href: "/search", label: "Search", heading: "Search" },
  { href: "/graph", label: "Knowledge Graph", heading: "Knowledge Graph" },
  { href: "/brief", label: "Daily Brief", heading: "Daily Brief" },
  { href: "/settings", label: "Settings", heading: "Settings" },
] as const;

test.beforeEach(async ({ page }) => {
  // Simulated OAuth (mock auth server): the shell is only reachable when signed in.
  await signInAs(page, "a");
});

test("/ redirects to the inbox and the shell renders", async ({ page }) => {
  await page.goto("/");
  await expect(page).toHaveURL(/\/inbox$/);
  await expect(page.getByRole("heading", { level: 1, name: "Inbox" })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Primary" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Skip to content" })).toBeAttached();
  await expect(page.getByRole("button", { name: "Toggle theme" })).toBeVisible();
});

test("every nav item routes to a real page", async ({ page }) => {
  await page.goto("/inbox");
  const nav = page.getByRole("navigation", { name: "Primary" });
  for (const route of ROUTES) {
    await nav.getByRole("link", { name: route.label }).click();
    await expect(page).toHaveURL(new RegExp(`${route.href}$`));
    await expect(page.getByRole("heading", { level: 1, name: route.heading })).toBeVisible();
    await expect(nav.getByRole("link", { name: route.label })).toHaveAttribute(
      "aria-current",
      "page",
    );
  }
});

test("Ctrl+K opens the command palette and navigates", async ({ page }) => {
  await page.goto("/inbox");
  await page.keyboard.press("Control+K");
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  await dialog.getByRole("option", { name: "Go to Databases" }).click();
  await expect(page).toHaveURL(/\/databases$/);
  await expect(dialog).toBeHidden();
});

test("theme toggle switches the dark class", async ({ page }) => {
  await page.goto("/settings");
  await page.getByRole("button", { name: "Dark", exact: true }).click();
  await expect(page.locator("html")).toHaveClass(/dark/);
  await page.getByRole("button", { name: "Light", exact: true }).click();
  await expect(page.locator("html")).not.toHaveClass(/dark/);
});

test("manifest is served", async ({ request }) => {
  const response = await request.get("/manifest.webmanifest");
  expect(response.ok()).toBe(true);
  expect((await response.json()).name).toBe("Devasya");
});
