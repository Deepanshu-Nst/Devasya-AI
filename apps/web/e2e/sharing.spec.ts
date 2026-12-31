import { expect, test, type BrowserContext, type Page } from "@playwright/test";

import { newSignedInSession, signInAs, testUserInfo, uniqueTitle } from "./support/auth";
import { sendMessage, startTask } from "./support/chat";

// Identities come from the SIMULATED OAuth chooser (mock auth server), not from Google.
// Members API, invitations, e-mail verification (mock GET /auth/v1/user), the editor, Yjs
// sync and the collaboration server's live access revocation are real.

const editorRoot = (page: Page) => page.getByTestId("page-editor");
const syncStatus = (page: Page) => editorRoot(page).getByRole("status").first();
const editable = (page: Page) => editorRoot(page).locator('[contenteditable="true"]').first();

async function expectSynced(page: Page): Promise<void> {
  await expect(syncStatus(page)).toHaveAttribute("data-sync-state", "synced", {
    timeout: 20_000,
  });
}

async function typeInEditor(page: Page, text: string): Promise<void> {
  await editable(page).click();
  await page.keyboard.press("ControlOrMeta+End");
  await page.keyboard.type(text);
}

async function createInviteLink(
  page: Page,
  email: string,
  role: "editor" | "viewer",
): Promise<string> {
  await page.getByLabel("E-mail address").fill(email);
  await page.getByLabel("Role", { exact: true }).selectOption(role);
  await page.getByRole("button", { name: "Create invite link" }).click();
  const panel = page.getByTestId("invite-link-panel");
  await expect(panel).toContainText("This link is shown once");
  const link = await panel.getByTestId("invite-link").inputValue();
  expect(link).toMatch(/\/invite#token=.+/);
  return link;
}

const memberRow = (page: Page, email: string) =>
  page.getByTestId("member-row").filter({ hasText: email });

test.describe.configure({ mode: "serial" });

test.describe("Workspace sharing", () => {
  let owner: { context: BrowserContext; page: Page };
  let manage: Page; // owner's second tab for the members screen
  let guest: { context: BrowserContext; page: Page } | undefined;
  let pagePath = "";
  let workspaceName = "";
  let emails: { b: string; c: string; d: string };
  let inviteB = "";

  test.beforeAll(async ({ browser }) => {
    emails = {
      b: (await testUserInfo("b")).email,
      c: (await testUserInfo("c")).email,
      d: (await testUserInfo("d")).email,
    };
    owner = await newSignedInSession(browser, "a", "/pages");
    await owner.page.getByRole("button", { name: "Create page" }).click();
    await owner.page.waitForURL(/\/pages\/[0-9a-f-]{36}$/);
    await owner.page.getByRole("textbox", { name: "Page title" }).fill(uniqueTitle("Shared"));
    await expectSynced(owner.page);
    pagePath = new URL(owner.page.url()).pathname;
    workspaceName = (await owner.page.getByTestId("workspace-name").textContent()) ?? "";
    manage = await owner.context.newPage();
  });

  test.afterAll(async () => {
    await owner?.context.close();
    await guest?.context.close();
  });

  test("an owner sees an honest members screen and creates a one-time link", async () => {
    await manage.goto("/settings/members");
    await expect(manage.getByRole("heading", { name: "Members", level: 1 })).toBeVisible();
    await expect(manage.getByTestId("member-row")).toHaveCount(1);
    await expect(manage.getByText("Only you here")).toBeVisible();
    await expect(manage.getByTestId("member-row")).toContainText("You");
    await expect(manage.getByTestId("member-role")).toHaveText("Owner");

    inviteB = await createInviteLink(manage, emails.b, "editor");
    const row = manage.getByTestId("invitation-row").filter({ hasText: emails.b });
    await expect(row).toContainText("Pending");
    await expect(row).toContainText("Editor");
    // The one-time link disappears when dismissed and is not available after a reload.
    await manage.getByRole("button", { name: "Done" }).click();
    await expect(manage.getByTestId("invite-link-panel")).toHaveCount(0);
    await manage.reload();
    await expect(manage.getByTestId("invitation-row").filter({ hasText: emails.b })).toBeVisible();
    await expect(manage.getByTestId("invite-link")).toHaveCount(0);
  });

  test("a user with another e-mail cannot accept, and the token is hidden from the URL", async ({
    browser,
  }) => {
    const other = await browser.newContext();
    const page = await other.newPage();
    // Signed-out visit: sent to sign-in, then back to /invite with the token kept.
    await signInAs(page, "d", inviteB);
    await expect(page.getByTestId("invite-workspace")).toHaveText(workspaceName);
    expect(page.url()).not.toContain("token");
    expect(new URL(page.url()).hash).toBe("");
    await page.getByRole("button", { name: "Accept invitation" }).click();
    await expect(page.getByTestId("invite-problem")).toContainText("Wrong account");
    // The mismatch did not make Dave a member.
    await other.close();
  });

  test("a user whose e-mail is not verified cannot accept", async ({ browser }) => {
    await manage.goto("/settings/members");
    const inviteC = await createInviteLink(manage, emails.c, "viewer");
    const other = await browser.newContext();
    const page = await other.newPage();
    await signInAs(page, "c", inviteC);
    await page.getByRole("button", { name: "Accept invitation" }).click();
    await expect(page.getByTestId("invite-problem")).toContainText("E-mail not verified");
    await other.close();
    // Clean up so the pending list only has what the next steps expect.
    await manage.goto("/settings/members");
    await manage.getByRole("button", { name: `Revoke invitation for ${emails.c}` }).click();
    await expect(manage.getByTestId("invitation-row").filter({ hasText: emails.c })).toHaveCount(0);
  });

  test("the invited user accepts, joins the workspace and collaborates", async ({ browser }) => {
    guest = { context: await browser.newContext(), page: undefined as unknown as Page };
    guest.page = await guest.context.newPage();
    const page = guest.page;
    await signInAs(page, "b", inviteB);
    await expect(page.getByTestId("invite-workspace")).toHaveText(workspaceName);
    await expect(page.getByTestId("invite-role")).toContainText("Editor");
    await page.getByRole("button", { name: "Accept invitation" }).click();
    await page.waitForURL(/\/pages$/);
    await expect(page.getByTestId("workspace-name")).toHaveText(workspaceName);

    // Used link: a different person cannot use it any more.
    const reuse = await browser.newContext();
    const reusePage = await reuse.newPage();
    await signInAs(reusePage, "d", inviteB);
    await expect(reusePage.getByTestId("invite-problem")).toContainText("Invitation already used");
    await reuse.close();

    // Members list: the owner sees the e-mail, the editor does not see others' e-mails.
    await manage.goto("/settings/members");
    const bobRowForOwner = memberRow(manage, emails.b);
    await expect(bobRowForOwner).toContainText("Editor");
    await expect(manage.getByTestId("invitation-row").filter({ hasText: emails.b })).toHaveCount(0);
    await page.goto("/settings/members");
    await expect(page.getByTestId("member-row")).toHaveCount(2);
    await expect(page.getByText(emails.b)).toHaveCount(0);
    await expect(page.getByText("Invite people")).toHaveCount(0);
    await expect(page.getByRole("button", { name: /^Actions for/ })).toHaveCount(0);
    await expect(page.getByText(emails.d)).toHaveCount(0);

    // Collaboration both ways.
    await page.goto(pagePath);
    await expectSynced(page);
    const fromOwner = `Owner says hi ${Date.now().toString(36)}`;
    await typeInEditor(owner.page, fromOwner);
    await expect(editorRoot(page)).toContainText(fromOwner, { timeout: 15_000 });
    const fromGuest = `Guest replies ${Date.now().toString(36)}`;
    await typeInEditor(page, fromGuest);
    await expect(editorRoot(owner.page)).toContainText(fromGuest, { timeout: 15_000 });
  });

  test("changing a member to viewer ends their edit access immediately", async () => {
    if (!guest) throw new Error("previous step did not run");
    const page = guest.page;
    await manage.goto("/settings/members");
    const row = memberRow(manage, emails.b);
    await row.getByRole("button", { name: /^Actions for/ }).click();
    await manage.getByRole("menuitem", { name: "Make viewer" }).click();
    await expect(row).toContainText("Viewer");
    await expect(row).toHaveAttribute("data-role", "viewer");

    // The live connection is closed server-side and re-authenticated read-only: the open
    // editor turns read-only by itself (no reload) and typing has no effect.
    await expect(editorRoot(page)).toHaveAttribute("data-editable", "false", { timeout: 20_000 });
    await expect(editorRoot(page).locator('[contenteditable="true"]')).toHaveCount(0);
    await expect(page.getByTestId("read-only-note")).toHaveText("View only");
    const blocked = `Blocked edit ${Date.now().toString(36)}`;
    await editorRoot(page).locator(".bn-editor").first().click();
    await page.keyboard.type(blocked);
    await expect(editorRoot(page)).not.toContainText(blocked);
    await page.waitForTimeout(3_000);
    await expect(editorRoot(owner.page)).not.toContainText(blocked);
    // The owner can still edit and the guest still reads.
    const ownerLine = `Owner after downgrade ${Date.now().toString(36)}`;
    await typeInEditor(owner.page, ownerLine);
    await expect(editorRoot(page)).toContainText(ownerLine, { timeout: 20_000 });

    // A fresh load shows a read-only editor.
    await page.reload();
    await expect(editorRoot(page)).toHaveAttribute("data-editable", "false", { timeout: 20_000 });
    await expect(editorRoot(page)).toContainText(ownerLine);
  });

  test("a viewer can ask and run read-only tasks but cannot save pages (G3)", async () => {
    if (!guest) throw new Error("previous step did not run");
    const page = guest.page;
    await page.goto("/ask");
    await expect(page.getByTestId("workspace-name")).toHaveText(workspaceName);
    // Saving a page is refused in plain words, and nothing is written.
    const note = `Viewer note ${Date.now().toString(36)}`;
    await sendMessage(page, `save: ${note}`, "capture");
    await expect(page.getByTestId("composer-error")).toHaveText(
      "You have view-only access to this workspace.",
    );
    await manage.goto("/pages");
    await expect(manage.getByText(note)).toHaveCount(0);
    // A task starts, says it is read-only and never offers Approve.
    // The task asks for a change; the server never offers a viewer's task a proposing tool.
    const pageId = pagePath.split("/").pop() ?? "";
    const { card } = await startTask(
      page,
      `Update the Shared page with a follow-up. [[agent:append ${pageId} | - [ ] viewer item]]`,
    );
    await expect(card.getByTestId("task-read-only")).toContainText("won't propose changes");
    await expect(card.getByTestId("task-status")).toHaveAttribute("data-phase", /done|failed/, {
      timeout: 60_000,
    });
    await expect(card.getByTestId("task-approve")).toHaveCount(0);
    await page.goto(pagePath);
    await expect(editorRoot(page)).not.toContainText("viewer item");
  });

  test("removing a member revokes access to the workspace", async () => {
    if (!guest) throw new Error("previous step did not run");
    const page = guest.page;
    await manage.goto("/settings/members");
    const row = memberRow(manage, emails.b);
    await row.getByRole("button", { name: /^Actions for/ }).click();
    await manage.getByRole("menuitem", { name: "Remove from workspace" }).click();
    await manage.getByRole("button", { name: "Remove", exact: true }).click();
    await expect(memberRow(manage, emails.b)).toHaveCount(0);
    await expect(manage.getByText("Only you here")).toBeVisible();

    // The open editor loses access without a reload: the denied connection refetches the
    // page, which is now not found for this user.
    await expect(page.getByRole("heading", { name: "Page not found" })).toBeVisible({
      timeout: 30_000,
    });
    await page.goto(pagePath);
    await expect(page.getByRole("heading", { name: "Page not found" })).toBeVisible();
    // Back in their own workspace, Alice is not listed.
    await page.goto("/settings/members");
    await expect(page.getByTestId("member-row")).toHaveCount(1);
    await expect(page.getByText("Alice Tester")).toHaveCount(0);
  });

  test("owners are protected and revoked invitations stop working", async ({ browser }) => {
    await manage.goto("/settings/members");
    // Nobody, including the owner themself, gets a management menu on an owner row.
    await expect(manage.getByRole("button", { name: /^Actions for/ })).toHaveCount(0);

    const link = await createInviteLink(manage, emails.d, "viewer");
    await manage.getByRole("button", { name: `Revoke invitation for ${emails.d}` }).click();
    await expect(manage.getByTestId("invitation-row").filter({ hasText: emails.d })).toHaveCount(0);
    const other = await browser.newContext();
    const page = await other.newPage();
    await signInAs(page, "d", link);
    await expect(page.getByTestId("invite-problem")).toContainText("Invitation revoked");
    await other.close();
  });
});
