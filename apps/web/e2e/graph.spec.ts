import { expect, test, type Page } from "@playwright/test";

import { newSignedInSession } from "./support/auth";
import { waitForGraphExtracted } from "./support/graph";
import { createIndexedPage, uniqueWord } from "./support/knowledge";

// M7 knowledge graph. Real: UI, API, indexing worker (entity/relationship extraction),
// collab, PostgreSQL. No LLM is involved in extraction here; if the server is configured
// with an LLM extractor it is the SIMULATED mock server.

const isGraphApi = (path: string) => (url: URL) =>
  url.pathname.includes("/graph/") && url.pathname.endsWith(path);

async function searchEntity(page: Page, query: string): Promise<void> {
  await page.getByTestId("graph-search").fill(query);
  const response = page.waitForResponse(
    (r) => new URL(r.url()).pathname.endsWith("/graph/nodes") && r.request().method() === "GET",
  );
  await page.getByTestId("graph-search-submit").click();
  expect((await response).ok()).toBe(true);
}

test("graph: extract a page, search an entity, explore, open evidence, confirm an inferred edge", async ({
  browser,
}) => {
  test.setTimeout(240_000);
  const { context, page } = await newSignedInSession(browser, "a");
  const word = uniqueWord();
  // Capitalized names so the extractor sees people, a project and a decision.
  const project = `Apollo${word}`;
  const source = await createIndexedPage(page, "Graph source", [
    `# Project ${project}`,
    `Ana Ortiz works on Project ${project}.`,
    `Ben Kim owns Project ${project} and works with Ana Ortiz.`,
    `Decision: the ${project} team decided to launch in May.`,
  ]);
  await waitForGraphExtracted(source.id);

  const stats = page.waitForResponse((r) => isGraphApi("/stats")(new URL(r.url())));
  await page.goto("/graph");
  await expect(page.getByRole("heading", { level: 1, name: "Knowledge Graph" })).toBeVisible();
  expect((await stats).ok()).toBe(true);
  await expect(page.getByTestId("graph-stats")).toBeVisible();

  // Search the project entity.
  await searchEntity(page, project);
  const result = page.getByTestId("graph-result").filter({ hasText: project }).first();
  await expect(result).toBeVisible();

  // Open its neighbourhood: the SVG ego network with the centre and its connections.
  const neighborhood = page.waitForResponse((r) =>
    new URL(r.url()).pathname.endsWith("/neighborhood"),
  );
  await result.click();
  expect((await neighborhood).ok()).toBe(true);
  const network = page.getByTestId("ego-network");
  await expect(network).toBeVisible();
  await expect(network.locator('[data-testid="graph-node"][data-depth="0"]')).toHaveCount(1);
  await expect(network.locator('[data-testid="graph-node"][data-depth="1"]').first()).toBeVisible();

  // Two steps deep is a separate, bounded request.
  const deeper = page.waitForResponse(
    (r) => new URL(r.url()).pathname.endsWith("/neighborhood") && r.url().includes("depth=2"),
  );
  await page.getByTestId("graph-depth-2").check();
  expect((await deeper).ok()).toBe(true);

  // Entity panel with evidence that links to the source page.
  const entity = page.getByTestId("entity-panel");
  await expect(entity.getByTestId("entity-name")).toContainText(project);
  const evidence = entity.getByTestId("graph-evidence-item").first();
  await expect(evidence).toBeVisible();
  await expect(evidence.getByRole("link")).toHaveAttribute(
    "href",
    new RegExp(`/pages/${source.id}`),
  );

  // Keyboard: nodes are focusable and Enter opens them.
  const firstNeighbour = network.locator('[data-testid="graph-node"][data-depth="1"]').first();
  await firstNeighbour.focus();
  await page.keyboard.press("Enter");
  await expect(firstNeighbour).toHaveAttribute("aria-pressed", "true");

  // Back to depth 1 and pick an inferred relationship: dashed and labelled "Inferred".
  await page.getByTestId("graph-depth-1").check();
  const inferred = page
    .getByTestId("graph-relationship")
    .filter({ has: page.locator('[data-fact-status="inferred"]') })
    .first();
  await expect(inferred).toBeVisible();
  const edgeId = await inferred.getAttribute("data-edge-id");
  expect(edgeId).toBeTruthy();
  await expect(
    network.locator(`[data-testid="graph-edge"][data-edge-id="${edgeId}"] line[stroke-dasharray]`),
  ).toHaveCount(1);
  await inferred.click();
  const edgePanel = page.getByTestId("edge-panel");
  await expect(edgePanel.getByTestId("fact-status")).toHaveText("Inferred");
  await expect(edgePanel.getByTestId("graph-evidence-item").first()).toBeVisible();

  // The owner confirms it; the new status comes from the server.
  const decision = page.waitForResponse((r) =>
    new URL(r.url()).pathname.endsWith(`/edges/${edgeId}/decision`),
  );
  await edgePanel.getByTestId("edge-confirm").click();
  expect((await decision).ok()).toBe(true);
  await expect(edgePanel.getByTestId("fact-status")).toHaveText("Confirmed");
  await expect(
    network.locator(`[data-testid="graph-edge"][data-edge-id="${edgeId}"]`),
  ).toHaveAttribute("data-edge-status", "confirmed");

  // Evidence opens the source page.
  await edgePanel.getByTestId("graph-evidence-item").first().getByRole("link").click();
  await expect(page).toHaveURL(new RegExp(`/pages/${source.id}`));

  // Insights and merge candidates load (real data or honest empty states).
  await page.goto("/graph");
  const insights = page.waitForResponse((r) => isGraphApi("/insights")(new URL(r.url())));
  await page.getByRole("tab", { name: "Insights" }).click();
  expect((await insights).ok()).toBe(true);
  await expect(page.getByTestId("graph-insights")).toBeVisible();
  const merges = page.waitForResponse((r) => isGraphApi("/merge-candidates")(new URL(r.url())));
  await page.getByRole("tab", { name: "Merge candidates" }).click();
  expect((await merges).ok()).toBe(true);
  await expect(page.getByTestId("merge-candidates")).toBeVisible();
  await context.close();
});
