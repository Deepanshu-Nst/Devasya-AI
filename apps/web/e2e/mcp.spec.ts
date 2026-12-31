import { execFile } from "node:child_process";
import { mkdirSync } from "node:fs";
import { join } from "node:path";
import { promisify } from "node:util";

import { expect, test, type Page } from "@playwright/test";

import { newSignedInSession } from "./support/auth";
import { createIndexedPage, uniqueWord } from "./support/knowledge";

// Scenario C (M4): an external MCP client uses Devasya. Real: the settings UI, the token
// API, the Devasya MCP server (served by the API), the OFFICIAL TypeScript MCP SDK client
// (e2e/support/mcp-client.ts, run as a child process), retrieval over indexed content, the
// changeset review UI, the collab document service and PostgreSQL. Simulated: only the
// identity provider (mock Supabase Auth).

const execFileAsync = promisify(execFile);
const MCP_URL = "http://127.0.0.1:8000/mcp";
const shotsDir = process.env.E2E_SCREENSHOTS_DIR;

async function shot(page: Page, name: string): Promise<void> {
  if (!shotsDir) return;
  mkdirSync(shotsDir, { recursive: true });
  await page.screenshot({ path: join(shotsDir, `${name}.png`), fullPage: true });
}

interface CallReport {
  name: string;
  isError?: boolean;
  structuredContent?: Record<string, unknown> | null;
  text?: string;
  protocolError?: { message: string };
}
interface ClientReport {
  connected: boolean;
  protocolVersion?: string | null;
  serverInfo?: { name: string } | null;
  tools?: string[];
  calls?: CallReport[];
  error?: { message: string };
}

/** Runs the official TypeScript SDK client script; the token travels in the environment. */
async function mcpClient(token: string | null, calls: [string, object][]): Promise<ClientReport> {
  const args = ["--experimental-strip-types", "--no-warnings", "e2e/support/mcp-client.ts"];
  args.push("--url", MCP_URL);
  for (const [name, input] of calls) args.push("--call", `${name}=${JSON.stringify(input)}`);
  const env = { ...process.env, MCP_TOKEN: token ?? "" };
  const { stdout } = await execFileAsync("node", args, { env, timeout: 90_000 });
  return JSON.parse(stdout.trim().split("\n").pop() ?? "{}") as ClientReport;
}

test("C: token in Settings → TS SDK client reads, proposes create_page → approve in the UI → applied", async ({
  browser,
}) => {
  test.setTimeout(240_000);
  const { context, page } = await newSignedInSession(browser, "a");
  const word = uniqueWord();
  const source = await createIndexedPage(page, "MCP source", [
    `# Field notes ${word}`,
    `The ${word} lighthouse keeper logs the tide every morning.`,
  ]);

  // 1. The user creates a read + propose token in Settings → Connected apps.
  await page.goto("/settings/integrations");
  await expect(page.getByTestId("mcp-server-url")).toHaveText(MCP_URL);
  await page.getByLabel("Token name").fill(`Scenario C ${word}`);
  await page.getByLabel("Read and propose").check();
  await page.getByTestId("token-create").click();
  const dialog = page.getByTestId("token-secret-dialog");
  await expect(dialog).toBeVisible();
  const secret = ((await dialog.getByTestId("token-secret").textContent()) ?? "").trim();
  expect(secret).toMatch(/^dvs_mcp_/);
  await shot(page, "mcp-scenario-token");
  await dialog.getByTestId("token-secret-done").click();

  // 2. The client connects, discovers tools, reads authorized content and requests a page.
  const newTitle = `Tide log ${word}`;
  const first = await mcpClient(secret, [
    ["search_workspace", { query: `${word} lighthouse keeper`, top_k: 3 }],
    ["get_page", { page_id: source.id }],
    ["create_page", { title: newTitle, content_markdown: `# Tides\n- ${word} high tide at six` }],
  ]);
  console.log(
    `[mcp] protocol=${first.protocolVersion} server=${first.serverInfo?.name} tools=${first.tools?.join(",")}`,
  );
  expect(first.connected).toBe(true);
  expect(first.serverInfo?.name).toBe("devasya");
  expect(first.tools).toEqual(
    expect.arrayContaining(["search_workspace", "get_page", "create_page"]),
  );
  expect(first.tools).toContain("inspect_changeset");
  const [search, read, proposed] = first.calls ?? [];
  expect(search?.isError).toBe(false);
  const hits = (search?.structuredContent?.results ?? []) as { page_id: string }[];
  expect(hits.some((h) => h.page_id === source.id)).toBe(true);
  expect(read?.structuredContent?.text).toContain(word);
  expect(proposed?.isError).toBe(false);
  expect(proposed?.structuredContent?.status).toBe("awaiting_approval");
  const changesetId = String(proposed?.structuredContent?.changeset_id);
  expect(changesetId).toMatch(/^[0-9a-f-]{36}$/);

  // 3. Nothing exists yet: the client sees the proposal as pending.
  const pending = await mcpClient(secret, [["inspect_changeset", { changeset_id: changesetId }]]);
  expect(pending.calls?.[0]?.structuredContent?.status).toBe("awaiting_approval");

  // 4. Devasya shows the pending changeset; the user approves it in the UI.
  await page.goto(`/delegate/changesets/${changesetId}`);
  const review = page.getByTestId("changeset-review");
  await expect(review).toBeVisible({ timeout: 30_000 });
  await expect(review.getByTestId("changeset-status")).toHaveText("Awaiting approval");
  await expect(review).toContainText(newTitle);
  await shot(page, "mcp-scenario-pending");
  await review.getByTestId("changeset-approve").click();
  await expect(review.getByTestId("changeset-status")).toHaveText("Applied", { timeout: 60_000 });
  await shot(page, "mcp-scenario-applied");

  // 5. The client now sees status applied.
  const applied = await mcpClient(secret, [["inspect_changeset", { changeset_id: changesetId }]]);
  expect(applied.calls?.[0]?.isError).toBe(false);
  expect(applied.calls?.[0]?.structuredContent?.status).toBe("applied");

  // 6. The page exists with the proposed content.
  await review.getByTestId("changeset-open-page").click();
  await expect(page).toHaveURL(/\/pages\/[0-9a-f-]{36}$/);
  await expect(page.getByTestId("page-editor")).toContainText(`${word} high tide at six`, {
    timeout: 30_000,
  });

  // 7. Revoking the token in the UI stops the client.
  await page.goto("/settings/integrations");
  await page.getByRole("button", { name: new RegExp(`Revoke Scenario C ${word}`) }).click();
  await page.getByTestId("token-revoke-confirm").click();
  const revoked = await mcpClient(secret, []);
  expect(revoked.connected).toBe(false);
  await context.close();
});

test("C: a read-only token cannot propose, and a foreign page id is not found", async ({
  browser,
}) => {
  test.setTimeout(180_000);
  const { context, page } = await newSignedInSession(browser, "a");
  const other = await newSignedInSession(browser, "b");
  const word = uniqueWord();
  const mine = await createIndexedPage(page, "MCP read-only", [
    `# Notes ${word}`,
    `Plain ${word}.`,
  ]);
  const theirs = await createIndexedPage(other.page, "MCP private", [
    `# Secret ${word}`,
    `x ${word}`,
  ]);

  await page.goto("/settings/integrations");
  await page.getByLabel("Token name").fill(`Read only ${word}`);
  await page.getByTestId("token-create").click();
  const dialog = page.getByTestId("token-secret-dialog");
  const secret = ((await dialog.getByTestId("token-secret").textContent()) ?? "").trim();
  await dialog.getByTestId("token-secret-done").click();

  const report = await mcpClient(secret, [
    ["get_page", { page_id: mine.id }],
    ["create_page", { title: "Not allowed" }],
    ["get_page", { page_id: theirs.id }],
  ]);
  expect(report.connected).toBe(true);
  expect(report.tools).not.toContain("create_page");
  const [own, write, foreign] = report.calls ?? [];
  expect(own?.isError).toBe(false);
  expect(write?.isError).toBe(true);
  expect(write?.text).toContain("insufficient_scope");
  expect(foreign?.isError).toBe(true);
  expect(foreign?.text).toContain("not_found");
  expect(JSON.stringify(report)).not.toContain(`Secret ${word}`);
  await context.close();
  await other.context.close();
});
