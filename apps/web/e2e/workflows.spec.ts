import { expect, test, type Page } from "@playwright/test";

import { apiJson, apiSession } from "./support/api";
import { newSignedInSession } from "./support/auth";
import { openTaskDetails, runStatus, startTask } from "./support/chat";
import { createIndexedPage, uniqueWord } from "./support/knowledge";

// M6 multi-agent workflows. Real: UI, API, agent worker (supervisor graph in LangGraph),
// SSE run events, tool registry, retrieval, PostgreSQL. SIMULATED: the LLM only
// (e2e/support/mock-llm-server.ts agent mode, scripted by [[agent:...]] directives in the
// task text; the supervisor, research and verification prompts get scripted replies there).
//
// V0/V1: there is no workflow picker. The chat chooses the workflow from the wording
// (features/workflows/route-task.ts): "Research … and prepare a summary" → research, a task
// with a list of two or more parts → complex, everything else → the single-step default.
// The chosen workflow is shown under "Details" on the task page (run-workflow).

/** Starts a task from the chat and checks the workflow the client chose and sent. */
async function startFromChat(
  page: Page,
  text: string,
  workflow: "research" | "complex",
): Promise<string> {
  await page.goto("/ask");
  const created = page.waitForResponse(
    (r) => r.request().method() === "POST" && new URL(r.url()).pathname.endsWith("/agent/runs"),
  );
  const { runId } = await startTask(page, text);
  const response = await created;
  expect(response.ok()).toBe(true);
  expect(response.request().postDataJSON()).toMatchObject({ workflow });
  return runId;
}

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

  const runId = await startFromChat(
    page,
    `Research what the ${word} onboarding guide says about mentors and prepare a summary. [[agent:search ${word} onboarding]]`,
    "research",
  );
  await openTaskDetails(page, runId);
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

  // Back in the chat, the task card shows the result.
  await page.goBack();
  const card = page.locator(`[data-testid="task-card"][data-run-id="${runId}"]`);
  await expect(card.getByTestId("task-status")).toHaveAttribute("data-phase", "done", {
    timeout: 30_000,
  });
  await expect(card.getByTestId("task-result")).toBeVisible();
  await context.close();
});

test("maintenance workflow requires a page and sends page_id (API; no chat wording picks it)", async ({
  browser,
}) => {
  const { context, page } = await newSignedInSession(browser, "a");
  const word = uniqueWord();
  const target = await createIndexedPage(page, "Workflow maintenance", [`Notes ${word}`]);
  const { token, workspaceId } = await apiSession(page);
  const path = `/workspaces/${workspaceId}/agent/runs`;

  const missing = await apiJson(token, "POST", path, {
    request: `Tidy ${word}`,
    idempotency_key: crypto.randomUUID(),
    workflow: "maintenance",
  });
  expect(missing.status).toBe(422);

  const created = await apiJson(token, "POST", path, {
    request: `Tidy ${word}`,
    idempotency_key: crypto.randomUUID(),
    workflow: "maintenance",
    page_id: target.id,
  });
  expect(created.status).toBe(202);
  const run = created.json as { id: string; workflow: string };
  expect(run.workflow).toBe("maintenance");

  await openTaskDetails(page, run.id);
  await expect(page.getByTestId("run-workflow")).toHaveAttribute("data-workflow", "maintenance");
  const cancel = page.getByTestId("run-cancel");
  if ((await cancel.count()) > 0) await cancel.click();
  await expect(runStatus(page)).toHaveAttribute(
    "data-run-status",
    /^(cancelled|completed|failed|waiting_approval)$/,
    { timeout: 60_000 },
  );
  await context.close();
});

test("a multi-part task runs as a multi-agent workflow and can be cancelled", async ({
  browser,
}) => {
  test.setTimeout(120_000);
  const { context, page } = await newSignedInSession(browser, "a");
  const word = uniqueWord();
  const runId = await startFromChat(
    page,
    `Update the ${word} notes page in two parts:\n- add a short summary\n- tag the page as reviewed\n[[agent:slow]]`,
    "complex",
  );
  await openTaskDetails(page, runId);
  await expect(page.getByTestId("run-workflow")).toHaveAttribute("data-workflow", "complex");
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
