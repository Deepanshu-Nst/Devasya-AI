import { expect, test, type Page } from "@playwright/test";

import { newSignedInSession, uniqueTitle } from "./support/auth";

// Identities come from the SIMULATED OAuth chooser (mock auth server), not from Google.
// The editor, Yjs sync, Hocuspocus authentication and Postgres persistence are all real.

const editorRoot = (page: Page) => page.getByTestId("page-editor");
const syncStatus = (page: Page) => editorRoot(page).getByRole("status").first();
const editable = (page: Page) => editorRoot(page).locator('[contenteditable="true"]').first();

async function expectSynced(page: Page): Promise<void> {
  await expect(syncStatus(page)).toHaveAttribute("data-sync-state", "synced", {
    timeout: 20_000,
  });
}

async function createPage(page: Page): Promise<string> {
  await page.getByRole("button", { name: "Create page" }).click();
  await page.waitForURL(/\/pages\/[0-9a-f-]{36}$/);
  await page.getByRole("textbox", { name: "Page title" }).fill(uniqueTitle("Collab"));
  await expectSynced(page);
  return new URL(page.url()).pathname;
}

async function typeInEditor(page: Page, text: string): Promise<void> {
  await editable(page).click();
  await page.keyboard.press("ControlOrMeta+End");
  await page.keyboard.type(text);
}

test("edits sync through Yjs, survive reload and reach a second session", async ({ browser }) => {
  const first = await newSignedInSession(browser, "a", "/pages");
  const path = await createPage(first.page);

  const firstLine = `Hello from session one ${Date.now().toString(36)}`;
  await typeInEditor(first.page, firstLine);
  await expect(editorRoot(first.page)).toContainText(firstLine);
  await expectSynced(first.page);

  // Reload: the document is restored from the collaboration server (Postgres-backed).
  await first.page.reload();
  await expectSynced(first.page);
  await expect(editorRoot(first.page)).toContainText(firstLine);

  // A second, independent browser session for the same authorised user.
  const second = await newSignedInSession(browser, "a", path);
  await expectSynced(second.page);
  await expect(editorRoot(second.page)).toContainText(firstLine);

  const secondLine = `Reply from session two ${Date.now().toString(36)}`;
  await typeInEditor(second.page, secondLine);
  await expect(editorRoot(first.page)).toContainText(secondLine, { timeout: 15_000 });

  const thirdLine = `Back from session one ${Date.now().toString(36)}`;
  await typeInEditor(first.page, thirdLine);
  await expect(editorRoot(second.page)).toContainText(thirdLine, { timeout: 15_000 });

  await first.context.close();
  await second.context.close();
});

test("offline edits are kept locally and synchronise after reconnecting", async ({ browser }) => {
  const first = await newSignedInSession(browser, "a", "/pages");
  const path = await createPage(first.page);
  const second = await newSignedInSession(browser, "a", path);
  await expectSynced(second.page);

  await first.context.setOffline(true);
  await expect(syncStatus(first.page)).toHaveAttribute("data-sync-state", /offline|reconnecting/, {
    timeout: 20_000,
  });
  const offlineLine = `Written while offline ${Date.now().toString(36)}`;
  await typeInEditor(first.page, offlineLine);
  await expect(editorRoot(first.page)).toContainText(offlineLine);
  // The other session cannot have it yet.
  await expect(editorRoot(second.page)).not.toContainText(offlineLine);

  await first.context.setOffline(false);
  await expectSynced(first.page);
  await expect(editorRoot(second.page)).toContainText(offlineLine, { timeout: 20_000 });
  // CRDT merge: the line exists exactly once in both sessions.
  for (const page of [first.page, second.page]) {
    const text = (await editorRoot(page).innerText()).split(offlineLine).length - 1;
    expect(text).toBe(1);
  }

  await first.context.close();
  await second.context.close();
});

test("another user cannot open the document", async ({ browser }) => {
  const owner = await newSignedInSession(browser, "a", "/pages");
  const path = await createPage(owner.page);
  const secret = `Private to A ${Date.now().toString(36)}`;
  await typeInEditor(owner.page, secret);
  await expectSynced(owner.page);

  const intruder = await newSignedInSession(browser, "b", path);
  await expect(
    intruder.page.getByRole("heading", { level: 1, name: "Page not found" }),
  ).toBeVisible();
  await expect(intruder.page.getByTestId("page-editor")).toHaveCount(0);
  await expect(intruder.page.getByText(secret)).toHaveCount(0);

  await owner.context.close();
  await intruder.context.close();
});
