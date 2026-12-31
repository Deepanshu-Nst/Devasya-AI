import { expect, test } from "@playwright/test";

import { newSignedInSession } from "./support/auth";
import { getBlocks, getIndexStatus, getPageVersion } from "./support/db";
import {
  createTitledPage,
  editorRoot,
  expectSynced,
  typeBlocks,
  uniqueWord,
} from "./support/knowledge";
import { waitForBlockText, waitForIndexed, poll } from "./support/worker";

// Scenario B. Everything here is real: the BlockNote editor, Yjs, the collab server's block
// projection and the ARQ indexing worker. No LLM is involved. Projection rows are read
// straight from PostgreSQL (read-only, restricted roles; see support/db.ts).
// Stale-overwrite protection of the embedding upsert is covered by the backend tests
// (apps/api/tests, test_indexing_*), not here.

// Line navigation keys differ by platform (Home/End jump to the document edges on macOS).
const LINE_END = process.platform === "darwin" ? "Meta+ArrowRight" : "End";
const LINE_START_SELECT = process.platform === "darwin" ? "Meta+Shift+ArrowLeft" : "Shift+Home";

test("B1: typed blocks are projected with type, nesting and heading path, then indexed", async ({
  browser,
}) => {
  test.setTimeout(120_000);
  const { context, page } = await newSignedInSession(browser, "a");
  const word = uniqueWord();
  const created = await createTitledPage(page, "Projection");
  await typeBlocks(page, [
    `# Plan ${word}`,
    `First paragraph about ${word} mountains.`,
    `Second paragraph about ${word} rivers.`,
    `- Parent item ${word}`,
    `>> Nested child ${word}`,
  ]);

  const blocks = await waitForBlockText(created.id, `Nested child ${word}`);
  const byText = (needle: string) => blocks.find((b) => b.text.includes(needle));

  const heading = byText(`Plan ${word}`)!;
  expect(heading.block_type).toBe("heading");
  expect(heading.heading_path).toEqual([]);

  const first = byText("First paragraph")!;
  expect(first.block_type).toBe("paragraph");
  expect(first.heading_path).toEqual([`Plan ${word}`]);
  expect(first.depth).toBe(0);

  const parent = byText("Parent item")!;
  const child = byText("Nested child")!;
  expect(parent.block_type).toBe("bulletListItem");
  expect(child.block_type).toBe("bulletListItem");
  expect(child.depth).toBe(1);
  expect(child.parent_block_id).toBe(parent.id);
  expect(child.heading_path).toEqual([`Plan ${word}`]);

  // Document order and stable editor block ids.
  const ordinals = blocks.map((b) => b.ordinal);
  expect([...ordinals].sort((x, y) => x - y)).toEqual(ordinals);
  expect(new Set(blocks.map((b) => b.source_block_id)).size).toBe(blocks.length);

  // The worker embedded it. `embedding_model` records which provider ran (real vs hash).
  const status = await waitForIndexed(created.id);
  expect(status.embedded_count).toBeGreaterThanOrEqual(5);
  console.log(`[B1] indexed with embedding model: ${status.embedding_model}`);
  await context.close();
});

test("B2: editing a block bumps its revision only; deleting a block removes it", async ({
  browser,
}) => {
  test.setTimeout(120_000);
  const { context, page } = await newSignedInSession(browser, "a");
  const word = uniqueWord();
  const created = await createTitledPage(page, "Revisions");
  await typeBlocks(page, [`# Notes ${word}`, `Alpha ${word} stays.`, `Beta ${word} goes away.`]);
  const before = await waitForBlockText(created.id, "Beta");
  await waitForIndexed(created.id);
  const versionBefore = await getPageVersion(created.id);

  const alphaBefore = before.find((b) => b.text.startsWith("Alpha"))!;
  const headingBefore = before.find((b) => b.block_type === "heading")!;

  // Edit: append to the Alpha paragraph.
  await editorRoot(page).getByText(`Alpha ${word} stays.`).click();
  await page.keyboard.press(LINE_END);
  await page.keyboard.type(" Edited");
  const edited = await poll(
    "the edited paragraph in the projection",
    () => getBlocks(created.id),
    (rows) => rows.some((b) => b.text.endsWith("Edited")),
  );
  const alphaAfter = edited.find((b) => b.source_block_id === alphaBefore.source_block_id)!;
  expect(alphaAfter.text).toBe(`Alpha ${word} stays. Edited`);
  expect(alphaAfter.source_revision).toBeGreaterThan(alphaBefore.source_revision);
  // Unchanged blocks keep their revision (diff-based projection).
  const headingAfter = edited.find((b) => b.source_block_id === headingBefore.source_block_id)!;
  expect(headingAfter.source_revision).toBe(headingBefore.source_revision);
  expect(await getPageVersion(created.id)).toBeGreaterThan(versionBefore);

  // Delete: empty the Beta paragraph, then remove the empty block.
  const betaId = before.find((b) => b.text.startsWith("Beta"))!.source_block_id;
  await editorRoot(page).getByText(`Beta ${word} goes away.`).click();
  await page.keyboard.press(LINE_END);
  await page.keyboard.press(LINE_START_SELECT);
  await page.keyboard.press("Backspace");
  await page.keyboard.press("Backspace");
  const after = await poll(
    "the deleted block to leave the projection",
    () => getBlocks(created.id),
    (rows) => !rows.some((b) => b.source_block_id === betaId || b.text.includes("goes away")),
  );
  // (Which of the two merged blocks keeps its editor id is the editor's choice; the text is stable.)
  expect(after.map((b) => b.text)).toContain(`Alpha ${word} stays. Edited`);
  expect(after.length).toBe(before.length - 1);

  // Index status catches up with the newest projection (no stale or failed state).
  const status = await waitForIndexed(created.id);
  expect(status.block_count).toBe(after.length);
  const final = await getIndexStatus(created.id);
  expect(final?.status).toBe("indexed");
  await expectSynced(page);
  await context.close();
});
