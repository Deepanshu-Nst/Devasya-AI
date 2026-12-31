import { expect, test, type Page } from "@playwright/test";

import { newSignedInSession, signInAs, uniqueTitle } from "./support/auth";

// Identities come from the SIMULATED OAuth chooser (mock auth server), not from Google.

async function createRootPage(page: Page, title: string): Promise<string> {
  await page.getByRole("button", { name: "Create page" }).click();
  await page.waitForURL(/\/pages\/[0-9a-f-]{36}$/);
  const pageId = new URL(page.url()).pathname.split("/").pop() ?? "";
  const titleInput = page.getByRole("textbox", { name: "Page title" });
  await titleInput.fill(title);
  await expect(page.getByTestId("title-save-status").filter({ hasText: /^Saved$/ })).toBeVisible();
  return pageId;
}

// V0/V1: the page tree lives beside the content on /pages and /pages/<id> (lg+ screens; the
// Desktop Chrome viewport is 1280 px wide), no longer in the app sidebar.
const tree = (page: Page) =>
  page.getByTestId("pages-tree-panel").getByRole("tree", { name: "Pages" });

test("user A creates a page, it appears in the page tree and can be renamed and archived", async ({
  page,
}) => {
  await signInAs(page, "a", "/pages");
  await expect(page.getByTestId("workspace-name")).toBeVisible();
  await expect(page.getByTestId("pages-tree-panel")).toBeVisible();
  // The app sidebar is about conversations: no page tree there.
  await expect(page.getByRole("complementary", { name: "Sidebar" }).getByRole("tree")).toHaveCount(
    0,
  );

  const title = uniqueTitle("Alpha");
  const pageId = await createRootPage(page, title);

  // The page tree shows the page, highlighted as the current page.
  const item = tree(page).getByRole("treeitem", { name: title });
  await expect(item).toBeVisible();
  await expect(item).toHaveAttribute("aria-current", "page");
  await expect(page.getByRole("heading", { level: 1, name: title })).toBeAttached();

  // Rename from the tree with F2.
  const renamed = uniqueTitle("Beta");
  await item.focus();
  await page.keyboard.press("F2");
  const input = tree(page).getByRole("textbox", { name: "Page title" });
  await input.fill(renamed);
  await input.press("Enter");
  await expect(tree(page).getByRole("treeitem", { name: renamed })).toBeVisible();
  await expect(page.getByRole("textbox", { name: "Page title" }).last()).toHaveValue(renamed);

  // Reload: the title is persisted by the API.
  await page.reload();
  await expect(tree(page).getByRole("treeitem", { name: renamed })).toBeVisible();

  // Archive with the Delete key and a confirmation dialog.
  await tree(page).getByRole("treeitem", { name: renamed }).focus();
  await page.keyboard.press("Delete");
  const dialog = page.getByRole("dialog", { name: "Archive page?" });
  await expect(dialog).toBeVisible();
  await dialog.getByRole("button", { name: "Archive" }).click();
  await expect(page).toHaveURL(/\/pages$/);
  await expect(page.getByRole("treeitem", { name: renamed })).toHaveCount(0);

  // The archived page is gone for everyone, including its owner.
  await page.goto(`/pages/${pageId}`);
  await expect(page.getByRole("heading", { level: 1, name: "Page not found" })).toBeVisible();
});

test("nested pages: create inside a page, expand lazily, move to the top level", async ({
  page,
}) => {
  await signInAs(page, "a", "/pages");
  const parentTitle = uniqueTitle("Parent");
  await createRootPage(page, parentTitle);

  const parent = tree(page).getByRole("treeitem", { name: parentTitle });
  await parent.getByRole("button", { name: /Create a page inside/ }).click({ force: true });
  await page.waitForURL(/\/pages\/[0-9a-f-]{36}$/);
  const childTitle = uniqueTitle("Child");
  const childInput = page.getByRole("textbox", { name: "Page title" });
  await expect(childInput).toHaveValue(""); // the new, untitled child page has loaded
  await childInput.fill(childTitle);
  await expect(page.getByTestId("title-save-status").filter({ hasText: /^Saved$/ })).toBeVisible();

  const child = tree(page).getByRole("treeitem", { name: childTitle });
  await expect(child).toBeVisible();
  await expect(child).toHaveAttribute("aria-level", "2");
  await expect(page.getByRole("navigation", { name: "Breadcrumb" })).toContainText(parentTitle);

  // Keyboard: collapse the parent with ArrowLeft, expand with ArrowRight.
  await tree(page).getByRole("treeitem", { name: parentTitle }).focus();
  await page.keyboard.press("ArrowLeft");
  await expect(child).toHaveCount(0);
  await page.keyboard.press("ArrowRight");
  await expect(tree(page).getByRole("treeitem", { name: childTitle })).toBeVisible();

  // Move the child to the top level through the dialog.
  await tree(page).getByRole("treeitem", { name: childTitle }).click({ button: "right" });
  await page.getByRole("menuitem", { name: "Move to…" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: "Top level (workspace root)" }).click();
  await dialog.getByRole("button", { name: "Move", exact: true }).click();
  await expect(dialog).toBeHidden();
  await expect(tree(page).getByRole("treeitem", { name: childTitle })).toHaveAttribute(
    "aria-level",
    "1",
  );
});

test("user B cannot open user A's page (not found) and never sees A's tree", async ({
  browser,
}) => {
  const a = await newSignedInSession(browser, "a", "/pages");
  const title = uniqueTitle("Private");
  const pageId = await createRootPage(a.page, title);

  const b = await newSignedInSession(browser, "b", "/pages");
  await b.page.goto(`/pages/${pageId}`);
  await expect(b.page.getByRole("heading", { level: 1, name: "Page not found" })).toBeVisible();
  await expect(b.page.getByText(title)).toHaveCount(0);
  await expect(b.page.getByRole("treeitem", { name: title })).toHaveCount(0);

  // A still has access in a separate browser context.
  await a.page.goto(`/pages/${pageId}`);
  await expect(a.page.getByRole("textbox", { name: "Page title" })).toHaveValue(title);

  await a.context.close();
  await b.context.close();
});

test("sign-out removes access to a page URL", async ({ page }) => {
  await signInAs(page, "a", "/pages");
  const pageId = await createRootPage(page, uniqueTitle("Gamma"));
  await page.getByRole("button", { name: /Account menu for/ }).click();
  await page.getByRole("menuitem", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/sign-in$/);
  await page.goto(`/pages/${pageId}`);
  await expect(page).toHaveURL(/\/sign-in\?next=/);
});
