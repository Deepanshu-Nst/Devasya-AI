import { mkdirSync } from "node:fs";
import { join } from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { signInAs } from "./support/auth";

// Opt-in UI review tour: E2E_SCREENSHOTS_DIR=/some/dir pnpm test:e2e e2e/ui-tour.spec.ts
// Visits every user-facing route (desktop and a phone viewport) and saves a screenshot of
// each, so the whole product can be reviewed side by side. It asserts only that each route
// renders its main landmark without an error screen.
const dir = process.env.E2E_SCREENSHOTS_DIR;
test.skip(!dir, "set E2E_SCREENSHOTS_DIR to capture screenshots");

const ROUTES: { name: string; path: string }[] = [
  { name: "home", path: "/ask" },
  { name: "legacy-home", path: "/home" },
  { name: "conversations", path: "/conversations" },
  { name: "pages", path: "/pages" },
  { name: "search", path: "/search?q=roadmap" },
  { name: "review", path: "/review" },
  { name: "tasks", path: "/delegate" },
  { name: "inbox", path: "/inbox" },
  { name: "talk", path: "/talk" },
  { name: "settings", path: "/settings" },
  { name: "members", path: "/settings/members" },
  { name: "integrations", path: "/settings/integrations" },
  { name: "graph", path: "/graph" },
  { name: "responsible-ai", path: "/responsible-ai" },
  { name: "evaluation", path: "/evaluation" },
  { name: "missing-page", path: "/pages/00000000-0000-4000-8000-000000000000" },
  { name: "missing-run", path: "/delegate/runs/00000000-0000-4000-8000-000000000000" },
];

async function visit(page: Page, path: string): Promise<void> {
  await page.goto(path);
  await expect(page.getByRole("main")).toBeVisible({ timeout: 30_000 });
  await page.waitForLoadState("networkidle").catch(() => undefined);
  await page.waitForTimeout(600);
}

for (const viewport of [
  { label: "desktop", width: 1280, height: 800, scheme: "light" },
  { label: "phone", width: 390, height: 844, scheme: "light" },
  { label: "dark", width: 1280, height: 800, scheme: "dark" },
] as const) {
  test(`ui tour (${viewport.label})`, async ({ browser }) => {
    test.setTimeout(240_000);
    mkdirSync(dir ?? ".", { recursive: true });
    const context = await browser.newContext({
      viewport: { width: viewport.width, height: viewport.height },
      colorScheme: viewport.scheme,
    });
    const page = await context.newPage();
    await page.goto("/");
    await page.screenshot({ path: join(dir ?? ".", `tour-${viewport.label}-landing.png`) });
    await signInAs(page, "a", "/ask");
    for (const route of ROUTES) {
      await visit(page, route.path);
      await page.screenshot({
        path: join(dir ?? ".", `tour-${viewport.label}-${route.name}.png`),
      });
    }
    await context.close();
  });
}
