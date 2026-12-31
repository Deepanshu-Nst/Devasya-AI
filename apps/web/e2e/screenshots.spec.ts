import { mkdirSync } from "node:fs";
import { join } from "node:path";

import { expect, test } from "@playwright/test";

import { signInAs, uniqueTitle } from "./support/auth";

// Opt-in: E2E_SCREENSHOTS_DIR=/some/dir pnpm test:e2e e2e/screenshots.spec.ts
const dir = process.env.E2E_SCREENSHOTS_DIR;
test.skip(!dir, "set E2E_SCREENSHOTS_DIR to capture screenshots");

for (const scheme of ["light", "dark"] as const) {
  test(`screenshots (${scheme})`, async ({ browser }) => {
    mkdirSync(dir ?? ".", { recursive: true });
    const context = await browser.newContext({
      colorScheme: scheme,
      viewport: { width: 1280, height: 800 },
    });
    const page = await context.newPage();
    const shot = (name: string) =>
      page.screenshot({ path: join(dir ?? ".", `${name}-${scheme}.png`) });

    await page.goto("/sign-in");
    await expect(page.getByRole("button", { name: "Continue with Google" })).toBeVisible();
    await shot("sign-in");

    await signInAs(page, "a", "/ask");
    await expect(page.getByTestId("ask-landing")).toBeVisible();
    await expect(page.getByTestId("starter-suggestion").first()).toBeVisible();
    await shot("chat-landing");

    await page.goto("/pages");
    const tree = page.getByTestId("pages-tree-panel").getByRole("tree", { name: "Pages" });
    const titles = [uniqueTitle("Product roadmap"), uniqueTitle("Meeting notes")];
    for (const title of titles) {
      await page.getByRole("button", { name: "Create page" }).click();
      await page.waitForURL(/\/pages\/[0-9a-f-]{36}$/);
      const input = page.getByRole("textbox", { name: "Page title" });
      await expect(input).toHaveValue("");
      await input.fill(title);
      await expect(
        page.getByTestId("title-save-status").filter({ hasText: /^Saved$/ }),
      ).toBeVisible();
    }
    const parent = tree.getByRole("treeitem", { name: titles[0] });
    await parent.getByRole("button", { name: /Create a page inside/ }).click({ force: true });
    await page.waitForURL(/\/pages\/[0-9a-f-]{36}$/);
    const child = uniqueTitle("Q3 milestones");
    const childInput = page.getByRole("textbox", { name: "Page title" });
    await expect(childInput).toHaveValue("");
    await childInput.fill(child);
    await expect(
      page.getByTestId("title-save-status").filter({ hasText: /^Saved$/ }),
    ).toBeVisible();
    await expect(tree.getByRole("treeitem", { name: child })).toBeVisible();
    await page.waitForTimeout(1200);
    await shot("pages-tree-and-page");
    await context.close();
  });
}
