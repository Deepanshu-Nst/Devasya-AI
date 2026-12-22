import { expect, test, type Page } from "@playwright/test";

import { newSignedInSession } from "./support/auth";
import { createIndexedPage, uniqueWord } from "./support/knowledge";

// M6 multi-agent workflows. Real: UI, API, agent worker (supervisor graph in LangGraph),
// SSE run events, tool registry, retrieval, PostgreSQL. SIMULATED: the LLM only
// (e2e/support/mock-llm-server.ts agent mode, scripted by [[agent:...]] directives in the
// task text; the supervisor, research and verification prompts get scripted replies there).

async function startWorkflow(
  page: Page,
  workflow: "research" | "plan_execute" | "maintenance" | "complex",
  task: string,
): Promise<string> {
  await page.goto("/delegate");
  await expect(page.getByRole("heading", { level: 1, name: "Agents" })).toBeVisible();
  // M9: the workflow is chosen automatically; experts pick one under "Advanced".
  await page.getByText("Advanced", { exact: true }).click();
  await page.getByTestId(`workflow-${workflow}`).check();
  await page.getByRole("textbox", { name: /What should the agent do/ }).fill(task);
  const created = page.waitForResponse(
    (r) => r.request().method() === "POST" && new URL(r.url()).pathname.endsWith("/agent/runs"),
  );
  await page.getByTestId("delegate-submit").click();
  const response = await created;
  expect(response.ok()).toBe(true);
  expect(response.request().postDataJSON()).toMatchObject({ workflow });
  await expect(page).toHaveURL(/\/delegate\/runs\/[0-9a-f-]{36}$/, { timeout: 30_000 });
  return new URL(page.url()).pathname.split("/").pop() ?? "";
}

const runStatus = (page: Page) => page.getByTestId("run-detail").getByTestId("run-status").first();

test("research workflow: subtasks by agent, verification verdict and a cited answer", async ({
  browser,
}) => {
  test.setTimeout(240_000);
  const { context, page } = await newSignedInSession(browser, "a");
  const word = uniqueWord();
  const source = await createIndexedPage(page, "Workflow research", [
    `# Onboarding ${word}`,
    `The ${word} onboarding guide says new hires meet their mentor on day one.`,
  ]);

  await startWorkflow(
    page,
    "research",
    `What does the ${word} onboarding guide say about mentors? [[agent:search ${word} onboarding]]`,
  );
  await expect(page.getByTestId("run-workflow")).toHaveAttribute("data-workflow", "research");

  // Real subtasks, grouped by agent, appear from persisted events and the REST detail.
  const trace = page.getByTestId("execution-trace");
  await expect(trace).toBeVisible({ timeout: 90_000 });
  await expect(trace.locator('[data-testid="agent-group"][data-agent="research"]')).toBeVisible({
    timeout: 90_000,
  });
  await expect(runStatus(page)).toHaveAttribute("data-run-status", "completed", {
    timeout: 120_000,
  });
  const subtasks = trace.getByTestId("subtask");
  expect(await subtasks.count()).toBeGreaterThan(0);
  for (const subtask of await subtasks.all()) {
    await expect(subtask).toHaveAttribute(
      "data-subtask-status",
      /^(done|failed|skipped|cancelled)$/,
    );
  }

  // Verification verdict from the verification agent.
  await expect(
    trace.locator('[data-testid="agent-group"][data-agent="verification"]'),
  ).toBeVisible();
  const verdict = page.getByTestId("verification-verdict");
  await expect(verdict).toBeVisible();
  await expect(verdict).toHaveAttribute("data-verdict", /^(pass|revise|fail)$/);
  await expect(page.getByTestId("verification-confidence")).toContainText("Confidence");

  // The final answer cites the workspace page; tool activity lists the real search.
  await expect(page.getByTestId("tool-activity")).toContainText("Searched the workspace");
  await expect(page.getByTestId("run-summary")).toBeVisible();
  await expect(
    page.getByTestId("source-item").filter({ hasText: source.title }).first(),
  ).toBeVisible();

  // The run history labels the workflow.
  await page.goto("/delegate");
  await expect(
    page.getByTestId("run-history-item").filter({ hasText: word }).first(),
  ).toContainText("Research");
  await context.close();
});

test("maintenance workflow requires a page and sends page_id", async ({ browser }) => {
  const { context, page } = await newSignedInSession(browser, "a");
  const word = uniqueWord();
  const target = await createIndexedPage(page, "Workflow maintenance", [`Notes ${word}`]);
  await page.goto("/delegate");
  await page.getByText("Advanced", { exact: true }).click();
  await page.getByTestId("workflow-maintenance").check();
  await page.getByRole("textbox", { name: /What should the agent do/ }).fill(`Tidy ${word}`);
  await expect(page.getByTestId("delegate-submit")).toBeDisabled();
  await page.getByTestId("workflow-page").selectOption(target.id);
  const created = page.waitForResponse(
    (r) => r.request().method() === "POST" && new URL(r.url()).pathname.endsWith("/agent/runs"),
  );
  await page.getByTestId("delegate-submit").click();
  expect((await created).request().postDataJSON()).toMatchObject({
    workflow: "maintenance",
    page_id: target.id,
  });
  await expect(page).toHaveURL(/\/delegate\/runs\/[0-9a-f-]{36}$/, { timeout: 30_000 });
  await expect(page.getByTestId("run-workflow")).toHaveAttribute("data-workflow", "maintenance");
  await page.getByTestId("run-cancel").click();
  await expect(runStatus(page)).toHaveAttribute(
    "data-run-status",
    /^(cancelled|completed|failed)$/,
    {
      timeout: 60_000,
    },
  );
  await context.close();
});

test("a multi-agent run can be cancelled while it works", async ({ browser }) => {
  test.setTimeout(120_000);
  const { context, page } = await newSignedInSession(browser, "a");
  await startWorkflow(page, "complex", "Take your time on this complex task. [[agent:slow]]");
  const cancel = page.getByTestId("run-cancel");
  await expect(cancel).toBeVisible();
  const cancelled = page.waitForResponse(
    (r) => r.request().method() === "POST" && new URL(r.url()).pathname.endsWith("/cancel"),
  );
  await cancel.click();
  expect((await cancelled).ok()).toBe(true);
  await expect(runStatus(page)).toHaveAttribute("data-run-status", "cancelled", {
    timeout: 60_000,
  });
  await expect(page.getByTestId("run-cancel")).toHaveCount(0);
  await context.close();
});
