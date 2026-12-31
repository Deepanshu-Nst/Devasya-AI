import { expect, test } from "@playwright/test";

import { newSignedInSession } from "./support/auth";

// Evaluation dashboard access control. The API allow-lists mock user "a" only
// (EVAL_DASHBOARD_USER_IDS in playwright.config.ts); everyone else must see a 404.
// Reports are the real ml/evaluation/reports artifacts (aggregate numbers only).

test("eval 1: the allow-listed user sees the report list and the retrieval metrics", async ({
  browser,
}) => {
  const { context, page } = await newSignedInSession(browser, "a");
  // V0/V1: linked only from Settings → Advanced.
  await page.goto("/settings");
  const advanced = page.getByTestId("settings-advanced");
  await advanced.locator("summary").click();
  await advanced.getByRole("link", { name: "Retrieval evaluation" }).click();
  await expect(page).toHaveURL(/\/evaluation$/);
  await expect(page.getByRole("heading", { level: 1, name: "Evaluation" })).toBeVisible();
  const reports = page.getByRole("navigation", { name: "Reports" });
  await expect(reports.getByRole("button").first()).toBeVisible();

  await reports
    .getByRole("button", { name: /Retrieval ablation/ })
    .first()
    .click();
  const table = page.getByRole("table", { name: "Retrieval metrics by mode" });
  await expect(table).toBeVisible();
  for (const mode of ["lexical", "semantic", "hybrid", "hybrid+rerank"]) {
    await expect(table.getByRole("rowheader", { name: mode, exact: true })).toBeVisible();
  }
  await expect(table.getByRole("columnheader", { name: "nDCG@10" })).toBeVisible();
  await expect(table.getByRole("columnheader", { name: "p95 (ms)" })).toBeVisible();
  await expect(
    page.getByRole("table", { name: "Paired comparisons with confidence intervals" }),
  ).toBeVisible();

  await reports
    .getByRole("button", { name: /benchmark/i })
    .first()
    .click();
  await expect(page.getByRole("table", { name: "Index cost by corpus size" })).toBeVisible();
  await context.close();
});

test("eval 2: any other user gets 'Not available' and the API answers 404", async ({ browser }) => {
  const { context, page } = await newSignedInSession(browser, "b");
  const apiResponse = page.waitForResponse(
    (r) => r.url().includes("/api/v1/evaluation/reports") && r.request().method() === "GET",
  );
  await page.goto("/evaluation");
  expect((await apiResponse).status()).toBe(404);
  await expect(page.getByRole("heading", { name: "Not available" })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Reports" })).toHaveCount(0);
  await expect(page.getByRole("table")).toHaveCount(0);
  await context.close();
});
