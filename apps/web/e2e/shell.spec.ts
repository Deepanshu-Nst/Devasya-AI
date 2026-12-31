import { expect, test } from "@playwright/test";

import { signInAs } from "./support/auth";

// V0/V1 navigation: Home (the chat), Conversations, Pages, Search; Review only while changes
// wait; Settings pinned at the bottom of the sidebar.
const ROUTES = [
  { href: "/ask", testId: "nav-home", heading: null },
  { href: "/conversations", testId: "nav-conversations", heading: "Conversations" },
  { href: "/pages", testId: "nav-pages", heading: "Pages" },
  { href: "/search", testId: "nav-search", heading: "Search" },
  { href: "/settings", testId: "nav-settings", heading: "Settings" },
] as const;

test.beforeEach(async ({ page }) => {
  // Simulated OAuth (mock auth server): the shell is only reachable when signed in.
  await signInAs(page, "a");
});

test("/ redirects to the chat and the shell renders", async ({ page }) => {
  await page.goto("/");
  await expect(page).toHaveURL(/\/ask$/);
  await expect(page.getByTestId("ask-landing")).toBeVisible();
  await expect(page.getByTestId("ask-greeting")).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Primary" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Skip to content" })).toBeAttached();
  await expect(page.getByRole("button", { name: "Toggle theme" })).toBeVisible();
});

test("old entry points redirect to the chat", async ({ page }) => {
  for (const path of ["/home", "/inbox", "/talk", "/delegate"]) {
    await page.goto(path);
    await expect(page).toHaveURL(/\/ask$/);
    await expect(page.getByTestId("ask-landing")).toBeVisible();
  }
});

test("every nav item routes to a real page", async ({ page }) => {
  await page.goto("/ask");
  const sidebar = page.getByRole("complementary", { name: "Sidebar" });
  for (const route of ROUTES) {
    await sidebar.getByTestId(route.testId).click();
    await expect(page).toHaveURL(new RegExp(`${route.href}$`));
    if (route.heading) {
      await expect(page.getByRole("heading", { level: 1, name: route.heading })).toBeVisible();
    } else {
      await expect(page.getByTestId("ask-landing")).toBeVisible();
    }
    await expect(sidebar.getByTestId(route.testId)).toHaveAttribute("aria-current", "page");
  }
  // Review is listed only while something waits (user "a" may have pending changes from
  // other specs); when it is there it opens the review list.
  const review = sidebar.getByTestId("nav-review");
  if ((await review.count()) > 0) {
    await expect(sidebar.getByTestId("nav-badge-review")).toBeVisible();
    await review.click();
    await expect(page).toHaveURL(/\/review$/);
    await expect(page.getByRole("heading", { level: 1, name: "Review" })).toBeVisible();
  }
});

test("Ctrl+K opens the command palette and navigates", async ({ page }) => {
  await page.goto("/ask");
  // The shortcut listener attaches on hydration; the enabled composer shows it has happened.
  await expect(page.getByTestId("composer-input")).toBeEnabled({ timeout: 30_000 });
  await page.keyboard.press("Control+K");
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  for (const gone of ["Go to Agents", "Go to Talk", "Go to Delegate", "Go to Knowledge graph"]) {
    await expect(dialog.getByRole("option", { name: gone })).toHaveCount(0);
  }
  await dialog.getByRole("option", { name: "Go to Pages" }).click();
  await expect(page).toHaveURL(/\/pages$/);
  await expect(dialog).toBeHidden();
});

test("developer surfaces are out of the nav; removed placeholders are 404s", async ({ page }) => {
  await page.goto("/ask");
  const sidebar = page.getByRole("complementary", { name: "Sidebar" });
  for (const gone of [
    "Databases",
    "Daily Brief",
    "Inbox",
    "Capture",
    "Talk",
    "Agents",
    "Knowledge graph",
    "Responsible AI",
  ]) {
    await expect(sidebar.getByRole("link", { name: gone, exact: true })).toHaveCount(0);
  }
  for (const path of ["/databases", "/brief"]) {
    const response = await page.goto(path);
    expect(response?.status()).toBe(404);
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
