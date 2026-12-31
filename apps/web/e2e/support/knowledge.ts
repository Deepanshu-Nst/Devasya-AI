import { expect, type Page } from "@playwright/test";

import { uniqueTitle } from "./auth";
import { waitForBlockText, waitForIndexed } from "./worker";

/** Shared helpers for the knowledge, search, Ask and safety specs. */

export const editorRoot = (page: Page) => page.getByTestId("page-editor");
const editable = (page: Page) => editorRoot(page).locator('[contenteditable="true"]').first();

export const isHashEmbeddings = process.env.E2E_EMBEDDING_PROVIDER === "hash";

/** A pronounceable-looking, unique, letters-only word (one full-text token). */
export function uniqueWord(prefix = "zq"): string {
  const letters = Array.from({ length: 8 }, () =>
    String.fromCharCode(97 + Math.floor(Math.random() * 26)),
  ).join("");
  return `${prefix}${letters}`;
}

export async function expectSynced(page: Page): Promise<void> {
  await expect(editorRoot(page).getByRole("status").first()).toHaveAttribute(
    "data-sync-state",
    "synced",
    { timeout: 20_000 },
  );
}

/** Starts from /pages (signed in), creates a titled page and returns its id. */
export async function createTitledPage(
  page: Page,
  prefix: string,
): Promise<{ id: string; title: string }> {
  await page.goto("/pages");
  await page.getByRole("button", { name: "Create page" }).click();
  await page.waitForURL(/\/pages\/[0-9a-f-]{36}$/);
  const id = new URL(page.url()).pathname.split("/").pop() ?? "";
  const title = uniqueTitle(prefix);
  await page.getByRole("textbox", { name: "Page title" }).fill(title);
  await expect(page.getByTestId("title-save-status").filter({ hasText: /^Saved$/ })).toBeVisible();
  await expectSynced(page);
  return { id, title };
}

/** Types into the real editor at the end of the document. */
export async function typeAtEnd(page: Page, text: string): Promise<void> {
  await editable(page).click();
  await page.keyboard.press("ControlOrMeta+End");
  await page.keyboard.type(text);
}

/**
 * Types one block per line. A line starting with `# ` becomes a heading and `- ` a bullet
 * (BlockNote input rules); a line starting with `>> ` is a bullet nested under the previous.
 */
export async function typeBlocks(page: Page, lines: string[]): Promise<void> {
  await editable(page).click();
  await page.keyboard.press("ControlOrMeta+End");
  for (const [index, raw] of lines.entries()) {
    const nested = raw.startsWith(">> ");
    if (nested) {
      await page.keyboard.press("Tab");
      await page.keyboard.type(raw.slice(3));
    } else {
      await page.keyboard.type(raw);
    }
    if (index < lines.length - 1) await page.keyboard.press("Enter");
  }
}

/** Creates a page, types the lines, and waits until projection and indexing finished. */
export async function createIndexedPage(
  page: Page,
  prefix: string,
  lines: string[],
): Promise<{ id: string; title: string }> {
  const created = await createTitledPage(page, prefix);
  await typeBlocks(page, lines);
  const last = lines[lines.length - 1]!.replace(/^(# |- |>> )/, "");
  await waitForBlockText(created.id, last);
  await waitForIndexed(created.id);
  return created;
}
