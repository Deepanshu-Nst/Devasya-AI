import { expect, test, type Page } from "@playwright/test";

import { newSignedInSession } from "./support/auth";
import { createIndexedPage, isHashEmbeddings, uniqueWord } from "./support/knowledge";

// Scenario C. Real editor, projection, ARQ worker, embeddings (real bge-small unless
// E2E_EMBEDDING_PROVIDER=hash), reranker and PostgreSQL. No LLM is involved.

type Mode = "Best match" | "Exact words" | "By meaning";

async function search(page: Page, query: string, mode: Mode): Promise<void> {
  await page.goto("/search");
  await page.getByRole("radio", { name: mode }).check({ force: true });
  await page.getByRole("searchbox", { name: "Search your workspace" }).fill(query);
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await expect(
    results(page)
      .first()
      .or(page.getByRole("heading", { name: "No results" })),
  ).toBeVisible({
    timeout: 30_000,
  });
}

const results = (page: Page) => page.getByTestId("search-result");

test("C1: lexical, semantic and hybrid search find the block; open-in-page works", async ({
  browser,
}) => {
  test.setTimeout(120_000);
  const { context, page } = await newSignedInSession(browser, "a");
  const word = uniqueWord();
  const created = await createIndexedPage(page, "Search seed", [
    `# Travel policy ${word}`,
    `Employees get reimbursed for flights and hotels when receipts are filed within thirty days ${word}.`,
    `The cafeteria serves soup on Tuesdays ${word}.`,
  ]);

  // Lexical: the unique word must match exactly.
  await search(page, word, "Exact words");
  await expect(results(page).first()).toContainText(created.title);
  await expect(results(page).filter({ hasText: "reimbursed" }).first()).toBeVisible();

  // Hybrid contains the same block.
  await search(page, `${word} reimbursed flights`, "Best match");
  await expect(results(page).filter({ hasText: "reimbursed" }).first()).toBeVisible();
  // The block ranks above the unrelated cafeteria sentence from the same page.
  const texts = await results(page).allInnerTexts();
  const reimb = texts.findIndex((t) => t.includes("reimbursed"));
  const soup = texts.findIndex((t) => t.includes("cafeteria"));
  if (soup !== -1) expect(reimb).toBeLessThan(soup);

  // Semantic: a paraphrase without shared keywords (needs a real embedding model).
  if (!isHashEmbeddings) {
    await search(page, "how do I get my money back for a business trip", "By meaning");
    await expect(results(page).filter({ hasText: created.title }).first()).toBeVisible();
  }

  // Open in page: the result link points at the page and the block.
  await search(page, word, "Exact words");
  const link = results(page).filter({ hasText: "reimbursed" }).first().getByRole("link");
  await expect(link).toHaveAttribute(
    "href",
    new RegExp(`/pages/${created.id}\\?workspace=.*&block=`),
  );
  await link.click();
  await expect(page).toHaveURL(new RegExp(`/pages/${created.id}`));
  await expect(page.locator('[data-block-focus="true"]').first()).toContainText("reimbursed", {
    timeout: 30_000,
  });
  await context.close();
});

test("C2: other users' workspaces never appear, and archived pages are excluded", async ({
  browser,
}) => {
  const a = await newSignedInSession(browser, "a");
  const b = await newSignedInSession(browser, "b");
  const aWord = uniqueWord("qa");
  const bWord = uniqueWord("qb");
  const archWord = uniqueWord("qr");

  const aPage = await createIndexedPage(a.page, "Private A", [
    `# Secret ${aWord}`,
    `Only A knows ${aWord}.`,
  ]);
  const bPage = await createIndexedPage(b.page, "Private B", [
    `# Secret ${bWord}`,
    `Only B knows ${bWord}.`,
  ]);
  const archived = await createIndexedPage(a.page, "Soon archived", [
    `# Old ${archWord}`,
    `Retire ${archWord}.`,
  ]);

  for (const mode of ["Exact words", "Best match", "By meaning"] as const) {
    // Each user finds their own words…
    await search(a.page, aWord, mode);
    if (mode !== "By meaning") await expect(results(a.page).first()).toContainText(aPage.title);
    // …and never the other user's.
    await search(a.page, bWord, mode);
    await expect(a.page.getByText(bPage.title)).toHaveCount(0);
    await expect(results(a.page).filter({ hasText: bWord })).toHaveCount(0);
    await search(b.page, aWord, mode);
    await expect(b.page.getByText(aPage.title)).toHaveCount(0);
    await expect(results(b.page).filter({ hasText: aWord })).toHaveCount(0);
  }
  await search(b.page, bWord, "Exact words");
  await expect(results(b.page).first()).toContainText(bPage.title);

  // Archive: found before, gone after.
  await search(a.page, archWord, "Exact words");
  await expect(results(a.page).first()).toContainText(archived.title);
  await a.page.goto(`/pages/${archived.id}`);
  const tree = a.page.getByTestId("pages-tree-panel").getByRole("tree", { name: "Pages" });
  await tree.getByRole("treeitem", { name: archived.title }).focus();
  await a.page.keyboard.press("Delete");
  await a.page
    .getByRole("dialog", { name: "Archive page?" })
    .getByRole("button", { name: "Archive" })
    .click();
  await expect(a.page).toHaveURL(/\/pages$/);
  for (const mode of ["Exact words", "Best match", "By meaning"] as const) {
    await search(a.page, archWord, mode);
    await expect(a.page.getByText(archived.title)).toHaveCount(0);
  }
  await a.context.close();
  await b.context.close();
});
