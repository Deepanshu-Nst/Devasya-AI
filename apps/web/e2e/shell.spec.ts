import { expect, test } from "@playwright/test";

import { signInAs } from "./support/auth";

// M9 navigation: task-oriented primary items, quieter secondary items, Settings at the bottom.
const ROUTES = [
  { href: "/home", label: "Home", heading: /^Welcome/ },
  { href: "/inbox", label: "Capture", heading: "Capture" },
  { href: "/pages", label: "Pages", heading: "Pages" },
  { href: "/review", label: "Review", heading: "Review" },
  { href: "/graph", label: "Knowledge graph", heading: /Knowledge graph/i },
  { href: "/talk", label: "Talk", heading: "Talk" },
  { href: "/settings", label: "Settings", heading: "Settings" },
] as const;

test.beforeEach(async ({ page }) => {
  // Simulated OAuth (mock auth server): the shell is only reachable when signed in.
  await signInAs(page, "a");
});

test("/ redirects to Home and the shell renders", async ({ page }) => {
  await page.goto("/");
  await expect(page).toHaveURL(/\/home$/);
  await expect(page.getByRole("heading", { level: 1, name: /^Welcome/ })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Primary" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Skip to content" })).toBeAttached();
  await expect(page.getByRole("button", { name: "Toggle theme" })).toBeVisible();
});

test("every nav item routes to a real page", async ({ page }) => {
  await page.goto("/home");
  // Settings sits below the primary navigation, in the same sidebar.
  const nav = page.getByRole("complementary", { name: "Sidebar" });
  for (const route of ROUTES) {
    await nav.getByRole("link", { name: route.label, exact: true }).click();
    await expect(page).toHaveURL(new RegExp(`${route.href}$`));
    await expect(page.getByRole("heading", { level: 1, name: route.heading })).toBeVisible();
    await expect(nav.getByRole("link", { name: route.label, exact: true })).toHaveAttribute(
      "aria-current",
      "page",
    );
  }
});

test("Ctrl+K opens the command palette and navigates", async ({ page }) => {
  await page.goto("/home");
  await page.keyboard.press("Control+K");
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  await dialog.getByRole("option", { name: "Go to Review" }).click();
  await expect(page).toHaveURL(/\/review$/);
  await expect(dialog).toBeHidden();
});

test("unfinished sections are out of the nav and their old links stay honest", async ({ page }) => {
  await page.goto("/home");
  const nav = page.getByRole("navigation", { name: "Primary" });
  for (const gone of ["Databases", "Daily Brief", "Inbox", "Responsible AI"]) {
    await expect(nav.getByRole("link", { name: gone, exact: true })).toHaveCount(0);
  }
  for (const path of ["/databases", "/brief"]) {
    await page.goto(path);
    await expect(page.getByRole("main")).toContainText(/(isn|aren).t available yet/i);
    await expect(page.getByRole("main")).not.toContainText(/\bM[1-9]\b|Coming in|Planned for/);
  }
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
