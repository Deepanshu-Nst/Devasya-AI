import { mkdirSync } from "node:fs";
import { join } from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { newSignedInSession, uniqueTitle } from "./support/auth";

// Settings → Connected apps (M4; was "Integrations"). Real: UI, API, MCP token and
// connection services, Fernet
// credential storage, the Devasya MCP endpoint, the SSRF guard (loopback allow-listed for
// this test only) and a real external MCP server built with the official TypeScript SDK
// (e2e/support/mcp-server.ts on 127.0.0.1:8124). Nothing here is a fake server.

const API = "http://127.0.0.1:8000";
const EXTERNAL_MCP_URL = "http://127.0.0.1:8124/mcp";
const shotsDir = process.env.E2E_SCREENSHOTS_DIR;

async function shot(page: Page, name: string): Promise<void> {
  if (!shotsDir) return;
  mkdirSync(shotsDir, { recursive: true });
  await page.screenshot({ path: join(shotsDir, `${name}.png`), fullPage: true });
}

/** A JSON-RPC `initialize` against the Devasya MCP endpoint; returns the HTTP status. */
async function mcpInitializeStatus(page: Page, secret: string): Promise<number> {
  const response = await page.request.post(`${API}/mcp`, {
    headers: {
      Authorization: `Bearer ${secret}`,
      "Content-Type": "application/json",
      Accept: "application/json, text/event-stream",
    },
    data: {
      jsonrpc: "2.0",
      id: 1,
      method: "initialize",
      params: {
        protocolVersion: "2025-03-26",
        capabilities: {},
        clientInfo: { name: "devasya-e2e", version: "0.0.0" },
      },
    },
  });
  return response.status();
}

test("tokens: create, secret shown once, list, revoke", async ({ browser }) => {
  const { context, page } = await newSignedInSession(browser, "a");
  await page.goto("/settings");
  await page.getByRole("link", { name: "Manage connected apps" }).click();
  await expect(page).toHaveURL(/\/settings\/integrations$/);
  await expect(page.getByRole("heading", { level: 1, name: "Connected apps" })).toBeVisible();
  // MCP is named once, in the technical note only.
  await expect(page.getByTestId("integrations-technical-note")).toContainText("MCP");

  // Connection instructions use the configured API base URL.
  await expect(page.getByTestId("mcp-server-url")).toHaveText(`${API}/mcp`);
  await expect(page.getByText("Authorization: Bearer <token>")).toBeVisible();

  const name = uniqueTitle("Cursor laptop");
  await page.getByLabel("Token name").fill(name);
  await page.getByLabel("Read and propose").check();
  await page.getByLabel("Expires after").selectOption("30");
  await page.getByTestId("token-create").click();

  const dialog = page.getByTestId("token-secret-dialog");
  await expect(dialog).toBeVisible();
  await expect(dialog).toContainText("only time");
  const secret = (await dialog.getByTestId("token-secret").textContent()) ?? "";
  expect(secret).toMatch(/^dvs_mcp_/);
  await shot(page, "integrations-token-secret");
  await expect(dialog.getByRole("button", { name: "Copy token" })).toBeVisible();

  // The real MCP endpoint accepts the token.
  expect(await mcpInitializeStatus(page, secret)).toBe(200);

  await dialog.getByTestId("token-secret-done").click();
  await expect(dialog).toBeHidden();

  // The list shows metadata only; the secret is gone from the page, also after a reload.
  const row = page.getByTestId("token-row").filter({ hasText: name });
  await expect(row).toHaveAttribute("data-token-state", "active");
  await expect(row).toContainText("Read and propose");
  await expect(row).toContainText(secret.slice(0, 10));
  expect(await page.content()).not.toContain(secret);
  await page.reload();
  await expect(page.getByTestId("token-row").filter({ hasText: name })).toBeVisible();
  expect(await page.content()).not.toContain(secret);

  // Revoke asks first; afterwards the endpoint refuses the token.
  await page.getByRole("button", { name: `Revoke ${name}` }).click();
  await expect(page.getByRole("dialog", { name: "Revoke this token?" })).toBeVisible();
  await page.getByTestId("token-revoke-confirm").click();
  await expect(row).toHaveAttribute("data-token-state", "revoked");
  expect(await mcpInitializeStatus(page, secret)).toBe(401);
  await context.close();
});

test("external servers: add, test, tool permissions, disable, disconnect; secrets stay hidden", async ({
  browser,
}) => {
  test.setTimeout(120_000);
  const { context, page } = await newSignedInSession(browser, "a");
  await page.goto("/settings/integrations");
  const serverName = `ts-${Date.now().toString(36)}`;

  // Validation happens before anything is sent.
  await page.getByLabel("Name", { exact: true }).fill("bad name!");
  await page.getByLabel("Server URL").fill("nope");
  await page.getByTestId("connection-add").click();
  await expect(page.getByText(/Use 1 to 40 letters/)).toBeVisible();
  await expect(page.getByText(/Enter a full URL/)).toBeVisible();

  const bearer = `bearer-secret-${Date.now()}`;
  await page.getByLabel("Name", { exact: true }).fill(serverName);
  await page.getByLabel("Server URL").fill(EXTERNAL_MCP_URL);
  await page.getByLabel("Authentication").selectOption("bearer");
  await page.getByLabel("Bearer token").fill(bearer);
  await page.getByTestId("connection-add").click();
  await expect(page.getByRole("status").filter({ hasText: `Added “${serverName}”` })).toBeVisible();

  // The secret field was wiped and the secret never appears again.
  await expect(page.getByLabel("Bearer token")).toHaveValue("");
  const card = page.getByTestId("mcp-connection").filter({ hasText: serverName });
  await expect(card).toContainText("bearer token (hidden)");
  await expect(card.getByTestId("connection-status")).toHaveText("Not tested");
  expect(await page.content()).not.toContain(bearer);

  // Test connection discovers the tools; all start disabled.
  await card.getByTestId("connection-test").click();
  await expect(card.getByTestId("connection-test-result")).toContainText("Found 3 tools", {
    timeout: 60_000,
  });
  await expect(card.getByTestId("connection-status")).toHaveText("Connected");
  const tools = card.getByTestId("mcp-tool");
  await expect(tools).toHaveCount(3);
  for (const name of ["ts_echo", "ts_add", "ts_inject"]) {
    await expect(card.locator(`[data-tool-name="${name}"] select`)).toHaveValue("disabled");
  }
  await expect(card).toContainText("New tools start disabled");
  await expect(card.locator('[data-tool-name="ts_echo"]')).toContainText("cannot see or call");

  // Choose permissions; the explanation follows the choice and the choice persists.
  const echo = card.locator('[data-tool-name="ts_echo"]');
  const add = card.locator('[data-tool-name="ts_add"]');
  await echo.getByLabel("Permission for ts_echo").selectOption("read_only");
  await expect(echo).toContainText("may call it on its own");
  await add.getByLabel("Permission for ts_add").selectOption("approval_required");
  await expect(add).toContainText("only after you approve it");
  await page.reload();
  const reloaded = page.getByTestId("mcp-connection").filter({ hasText: serverName });
  await expect(reloaded.locator('[data-tool-name="ts_echo"] select')).toHaveValue("read_only");
  await expect(reloaded.locator('[data-tool-name="ts_add"] select')).toHaveValue(
    "approval_required",
  );
  await expect(reloaded.locator('[data-tool-name="ts_inject"] select')).toHaveValue("disabled");
  await shot(page, "integrations-external-servers");

  // Recent invocations: none yet.
  await reloaded.getByRole("button", { name: "Show recent invocations" }).click();
  await expect(reloaded).toContainText("No tool calls yet");

  // Disable and enable.
  await reloaded.getByTestId("connection-toggle").click();
  await expect(reloaded.getByTestId("connection-status")).toHaveText("Disabled");
  await reloaded.getByTestId("connection-toggle").click();
  await expect(reloaded.getByTestId("connection-status")).not.toHaveText("Disabled");

  // Disconnect after confirmation.
  await reloaded.getByRole("button", { name: `Disconnect ${serverName}` }).click();
  const dialog = page.getByRole("dialog", { name: "Disconnect this server?" });
  await expect(dialog).toBeVisible();
  await dialog.getByTestId("connection-disconnect-confirm").click();
  await expect(page.getByTestId("mcp-connection").filter({ hasText: serverName })).toHaveCount(0);
  await context.close();
});

test("external servers: a private address is refused by the SSRF guard", async ({ browser }) => {
  const { context, page } = await newSignedInSession(browser, "a");
  await page.goto("/settings/integrations");
  await page.getByLabel("Name", { exact: true }).fill(`ssrf-${Date.now().toString(36)}`);
  await page.getByLabel("Server URL").fill("http://169.254.169.254/latest/meta-data");
  await page.getByTestId("connection-add").click();
  await expect(
    page.getByRole("alert").filter({ hasText: /not allowed|Check the values/ }),
  ).toBeVisible();
  await context.close();
});
