import { expect, test, type Page } from "@playwright/test";
import {
  mainNavigation,
  MEMBER_PASSWORD,
  newSignedOutPage,
  signInAsAdmin,
  signUpMember,
  submitSignIn,
} from "./auth-helpers";
import {
  auditActions,
  registerEnterpriseRun,
  resetAuthFixture,
  SEEDED_ENTERPRISE,
} from "./identity-control";

// The platform admin dashboard against the scripted worker (e2e/fixture-identity.ts) with web
// auth `required`. Accounts, links and keys are synthetic (`aw_invite_TEST_*`, `aw_live_TEST_*`).

const MEMBER_EMAIL = "member@acme.test";
const ACME_PAGE = `/admin/enterprises/${SEEDED_ENTERPRISE.enterpriseId}`;

test.beforeEach(async ({ request }) => resetAuthFixture(request));

const baseUrlOf = (testInfo: { project: { use: { baseURL?: string } } }) =>
  String(testInfo.project.use.baseURL);

/** A member signed in on their own browser context. */
async function memberSession(
  browser: Parameters<typeof newSignedOutPage>[0],
  baseURL: string,
  request: Parameters<typeof signUpMember>[1],
) {
  const session = await newSignedOutPage(browser, baseURL);
  await signUpMember(session.page, request, MEMBER_EMAIL);
  return session;
}

async function createKey(page: Page, name: string) {
  await page.goto("/settings?view=keys");
  await page.getByLabel("Key name").fill(name);
  await page.getByRole("button", { name: "Create key" }).click();
  await expect(page.getByTestId("new-key-token")).toBeVisible();
  await page.getByRole("button", { name: "I have saved the key" }).click();
}

test("an admin creates an enterprise and invites a member whose link is shown once", async ({
  page,
  browser,
}, testInfo) => {
  await signInAsAdmin(page);
  await expect(
    page.getByRole("heading", { level: 1, name: "Enterprises" }),
  ).toBeVisible();
  await expect(
    page.getByRole("link", { name: SEEDED_ENTERPRISE.name }),
  ).toBeVisible();
  const navigation = mainNavigation(page);
  for (const name of ["Overview", "Enterprises", "Users", "Controls", "Health"])
    await expect(
      navigation.getByRole("link", { name, exact: true }),
    ).toBeVisible();
  // The admin's sidebar is the admin pages only; the workspace pages are the members'.
  for (const name of ["Home", "Runs", "Experiments"])
    await expect(
      navigation.getByRole("link", { name, exact: true }),
    ).toHaveCount(0);

  await page.getByLabel("Name", { exact: true }).fill("Globex Labs");
  await page.getByLabel("Slug").fill("globex-labs");
  await page.getByRole("button", { name: "Create enterprise" }).click();
  await page
    .getByRole("link", { name: "Open it to invite its first member" })
    .click();
  await expect(page).toHaveURL(/\/admin\/enterprises\/[0-9a-f-]{36}$/);
  await expect(
    page.getByRole("heading", { level: 1, name: "Globex Labs" }),
  ).toBeVisible();

  // The worker returns the invite token once; the page shows it as a link.
  await page.getByLabel("Invitee's email").fill("new.member@globex.test");
  await page.getByRole("button", { name: "Create invite" }).click();
  const notice = page.getByRole("region", {
    name: "Copy the invite link for new.member@globex.test now",
  });
  await expect(notice).toBeFocused();
  await expect(notice).toContainText(
    "This is the only time this link is shown",
  );
  const link = (await page.getByTestId("revealed-link").textContent()) ?? "";
  expect(link).toMatch(
    new RegExp(
      `^${baseUrlOf(testInfo)}/accept-invite\\?token=aw_invite_TEST_\\d{4}$`,
    ),
  );

  await notice.getByRole("button", { name: "Copy link" }).click();
  await expect(
    notice.getByRole("button", { name: "Copied", exact: true }),
  ).toBeVisible();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(link);

  // Shown once: dismissing or reloading loses it for good.
  await notice.getByRole("button", { name: "I have copied the link" }).click();
  await expect(page.getByTestId("revealed-link")).toHaveCount(0);
  await page.reload();
  await expect(page.locator("body")).not.toContainText("aw_invite_TEST");

  const { context, page: member } = await newSignedOutPage(
    browser,
    baseUrlOf(testInfo),
  );
  await member.goto(link);
  await member.locator("#password").fill(MEMBER_PASSWORD);
  await member.locator("#confirm-password").fill(MEMBER_PASSWORD);
  await member
    .getByRole("button", { name: "Set password and sign in" })
    .click();
  await expect(
    member.getByRole("heading", { level: 1, name: "Home" }),
  ).toBeVisible();
  await expect(member.getByText("Globex Labs").first()).toBeVisible();
  await context.close();

  await page.reload();
  const users = page.getByRole("region", { name: /users/i }).first();
  await expect(users).toContainText("new.member@globex.test");

  // The same address cannot be invited again.
  await page.getByLabel("Invitee's email").fill("new.member@globex.test");
  await page.getByRole("button", { name: "Create invite" }).click();
  await expect(page.getByText(/already exists/i)).toBeVisible();
  await expect(page.getByTestId("revealed-link")).toHaveCount(0);
});

test("suspending an enterprise turns its members away until it is reactivated", async ({
  page,
  browser,
  request,
}, testInfo) => {
  const member = await memberSession(browser, baseUrlOf(testInfo), request);
  await signInAsAdmin(page);
  await page.goto(ACME_PAGE);

  await page.getByRole("button", { name: "Suspend enterprise" }).click();
  const sheet = page.getByRole("dialog");
  await expect(sheet).toContainText(
    "Every member of this enterprise is refused",
  );
  await sheet.getByRole("button", { name: "Cancel" }).click();
  await expect(
    page.getByRole("button", { name: "Reactivate enterprise" }),
  ).toHaveCount(0);

  await page.getByRole("button", { name: "Suspend enterprise" }).click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Suspend enterprise" })
    .click();
  await expect(
    page.getByRole("button", { name: "Reactivate enterprise" }),
  ).toBeVisible();

  // The member's next page load names the reason; signing in again is refused generically.
  await member.page.goto("/runs");
  await expect(member.page).toHaveURL(/\/login\?reason=suspended$/);
  await expect(
    member.page.getByRole("alert").filter({ hasText: "suspended" }),
  ).toContainText(
    "This account or its enterprise is suspended. Contact your administrator.",
  );
  await submitSignIn(member.page, MEMBER_EMAIL, MEMBER_PASSWORD);
  await expect(
    member.page.getByText("The email or password is incorrect."),
  ).toBeVisible();

  await page.getByRole("button", { name: "Reactivate enterprise" }).click();
  await expect(
    page.getByRole("button", { name: "Suspend enterprise" }),
  ).toBeVisible();

  await submitSignIn(member.page, MEMBER_EMAIL, MEMBER_PASSWORD);
  await expect(
    member.page.getByRole("heading", { level: 1, name: "Home" }),
  ).toBeVisible();
  await member.context.close();
});

test("an admin issues a reset link shown once, and the user resets and is signed in", async ({
  page,
  browser,
  request,
}, testInfo) => {
  const NEW_PASSWORD = "new-member-password-TEST-2";
  const member = await memberSession(browser, baseUrlOf(testInfo), request);
  await signInAsAdmin(page);
  await page.goto(ACME_PAGE);

  await page
    .getByRole("button", { name: `Reset password for ${MEMBER_EMAIL}` })
    .click();
  const sheet = page.getByRole("dialog");
  await expect(sheet).toContainText("one-time link");
  await sheet.getByRole("button", { name: "Cancel" }).click();
  await expect(page.getByTestId("revealed-link")).toHaveCount(0);

  await page
    .getByRole("button", { name: `Reset password for ${MEMBER_EMAIL}` })
    .click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Issue reset link" })
    .click();
  const notice = page.getByRole("region", {
    name: `Copy the password reset link for ${MEMBER_EMAIL} now`,
  });
  await expect(notice).toBeFocused();
  await expect(notice).toContainText(
    "This is the only time this link is shown",
  );
  const link = (await page.getByTestId("revealed-link").textContent()) ?? "";
  expect(link).toMatch(
    new RegExp(
      `^${baseUrlOf(testInfo)}/reset-password\\?token=aw_reset_TEST_\\d{4}$`,
    ),
  );
  await notice.getByRole("button", { name: "Copy link" }).click();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(link);

  // Shown once: dismissing or reloading loses it for good.
  await notice.getByRole("button", { name: "I have copied the link" }).click();
  await expect(page.getByTestId("revealed-link")).toHaveCount(0);
  await page.reload();
  await expect(page.locator("body")).not.toContainText("aw_reset_TEST");

  // The user opens the link in a fresh browser, sets a new password and is signed in.
  const fresh = await newSignedOutPage(browser, baseUrlOf(testInfo));
  await fresh.page.goto(link);
  await fresh.page.locator("#password").fill(NEW_PASSWORD);
  await fresh.page.locator("#confirm-password").fill(NEW_PASSWORD);
  await fresh.page
    .getByRole("button", { name: "Reset password and sign in" })
    .click();
  await expect(
    fresh.page.getByRole("heading", { level: 1, name: "Home" }),
  ).toBeVisible();

  // The reset ended the old session, the old password no longer works, and the link is spent.
  await member.page.goto("/runs");
  await expect(member.page).toHaveURL(/\/login\?next=%2Fruns$/);
  await submitSignIn(member.page, MEMBER_EMAIL, MEMBER_PASSWORD);
  await expect(
    member.page.getByText("The email or password is incorrect."),
  ).toBeVisible();
  await submitSignIn(member.page, MEMBER_EMAIL, NEW_PASSWORD);
  // Sign-in returns to where the member was going.
  await expect(member.page).toHaveURL(/\/runs$/);
  await fresh.page.context().clearCookies();
  await fresh.page.goto(link);
  await fresh.page.locator("#password").fill(NEW_PASSWORD);
  await fresh.page.locator("#confirm-password").fill(NEW_PASSWORD);
  await fresh.page
    .getByRole("button", { name: "Reset password and sign in" })
    .click();
  await expect(
    fresh.page.getByText("Reset link is invalid or expired"),
  ).toBeVisible();
  await fresh.context.close();
  await member.context.close();

  expect(await auditActions(request)).toEqual(
    expect.arrayContaining(["password.reset_requested", "password.reset"]),
  );
});

test("deactivating keeps the member's keys unless the admin ticks the counted option", async ({
  page,
  browser,
  request,
}, testInfo) => {
  const member = await memberSession(browser, baseUrlOf(testInfo), request);
  await createKey(member.page, "ci-pipeline");
  await member.context.close();
  await signInAsAdmin(page);
  await page.goto(ACME_PAGE);

  // The users table has an Email column and the actions in their own column on the right.
  const users = page.getByRole("region", { name: /^Users table/ });
  await expect(users.getByRole("columnheader")).toHaveText([
    "Email",
    "Status",
    "Role",
    "Created",
    "Actions",
  ]);

  // The option names how many keys it would revoke and starts unticked; ticking it revokes them.
  await page
    .getByRole("button", { name: `Deactivate ${MEMBER_EMAIL}` })
    .click();
  const sheet = page.getByRole("dialog");
  const revoke = sheet.getByRole("checkbox", {
    name: "Also revoke the 1 SDK key they created",
  });
  await expect(revoke).not.toBeChecked();
  await expect(sheet).toContainText("keys other members created keep working");
  await revoke.check();
  await sheet.getByRole("button", { name: "Deactivate user" }).click();
  await expect(
    page.getByText(
      `${MEMBER_EMAIL} is deactivated and signed out. 1 SDK key they created was revoked.`,
    ),
  ).toBeVisible();
  const keys = page.getByRole("region", { name: /SDK key table/ });
  await expect(keys.getByRole("row", { name: /ci-pipeline/ })).toContainText(
    "Revoked",
  );
  expect(await auditActions(request)).toEqual(
    expect.arrayContaining(["key.revoked", "user.status_changed"]),
  );

  // Reactivated with no active key left, the dialog says there is nothing to revoke.
  await page
    .getByRole("button", { name: `Reactivate ${MEMBER_EMAIL}` })
    .click();
  await page
    .getByRole("button", { name: `Deactivate ${MEMBER_EMAIL}` })
    .click();
  await expect(page.getByRole("dialog")).toContainText(
    "They have created no active SDK keys, so no key is revoked.",
  );
  await expect(page.getByRole("dialog").getByRole("checkbox")).toHaveCount(0);
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Cancel" })
    .click();

  // Sign in again, make a second key and deactivate without touching the option.
  const again = await newSignedOutPage(browser, baseUrlOf(testInfo));
  await again.page.goto("/login");
  await submitSignIn(again.page, MEMBER_EMAIL, MEMBER_PASSWORD);
  await expect(
    again.page.getByRole("heading", { level: 1, name: "Home" }),
  ).toBeVisible();
  await createKey(again.page, "batch-jobs");
  await again.context.close();

  await page.reload();
  await page
    .getByRole("button", { name: `Deactivate ${MEMBER_EMAIL}` })
    .click();
  await expect(
    page.getByRole("dialog").getByRole("checkbox", {
      name: "Also revoke the 1 SDK key they created",
    }),
  ).not.toBeChecked();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Deactivate user" })
    .click();
  await expect(
    page.getByText(
      `${MEMBER_EMAIL} is deactivated and signed out. The SDK keys they created still work.`,
    ),
  ).toBeVisible();
  await expect(keys.getByRole("row", { name: /batch-jobs/ })).toContainText(
    "Active",
  );
});

test("the reset dialog signs a member out everywhere at once", async ({
  page,
  browser,
  request,
}, testInfo) => {
  const member = await memberSession(browser, baseUrlOf(testInfo), request);
  await signInAsAdmin(page);
  await page.goto(ACME_PAGE);

  await page
    .getByRole("button", { name: `Reset password for ${MEMBER_EMAIL}` })
    .click();
  const sheet = page.getByRole("dialog");
  await expect(sheet).toContainText(
    "their sessions and current password keep working",
  );
  await sheet.getByRole("button", { name: "Sign out everywhere now" }).click();
  await expect(
    page.getByText(
      `${MEMBER_EMAIL} is signed out everywhere (1 session ended).`,
      { exact: false },
    ),
  ).toBeVisible();
  await expect(page.getByTestId("revealed-link")).toHaveCount(0);

  // The member's open browser loses its session; their password still signs in.
  await member.page.goto("/runs");
  await expect(member.page).toHaveURL(/\/login\?next=%2Fruns$/);
  await submitSignIn(member.page, MEMBER_EMAIL, MEMBER_PASSWORD);
  await expect(member.page).toHaveURL(/\/runs$/);
  await member.context.close();
  expect(await auditActions(request)).toContain("user.sessions_revoked");
});

test("an admin sees a member's key by prefix only and can revoke it", async ({
  page,
  browser,
  request,
}, testInfo) => {
  const member = await memberSession(browser, baseUrlOf(testInfo), request);
  await createKey(member.page, "ci-pipeline");
  await signInAsAdmin(page);
  await page.goto(ACME_PAGE);

  const keys = page.getByRole("region", { name: "SDK key table" });
  const row = keys.getByRole("row", { name: /ci-pipeline/ });
  await expect(row).toContainText("aw_live_TEST_000");
  await expect(page.locator("body")).not.toContainText("xxxxxxxx");

  await page.getByRole("button", { name: "Revoke key ci-pipeline" }).click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Revoke key" })
    .click();
  await expect(row).toContainText("Revoked");
  await expect(
    page.getByRole("button", { name: "Revoke key ci-pipeline" }),
  ).toHaveCount(0);

  // The member's own list agrees on the next load.
  await member.page.goto("/settings?view=keys");
  await expect(
    member.page.getByRole("row", { name: /ci-pipeline/ }),
  ).toContainText("Revoked");
  await member.context.close();
});

test("the audit log records the actions and never a token or password", async ({
  page,
  browser,
  request,
}, testInfo) => {
  const member = await memberSession(browser, baseUrlOf(testInfo), request);
  await createKey(member.page, "ci-pipeline");
  await member.context.close();
  await signInAsAdmin(page);
  await page.goto(ACME_PAGE);
  await page.getByRole("button", { name: "Revoke key ci-pipeline" }).click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Revoke key" })
    .click();
  await expect(
    page.getByText("Key “ci-pipeline” was revoked.").first(),
  ).toBeVisible();

  await mainNavigation(page).getByRole("link", { name: "Audit log" }).click();
  await expect(
    page.getByRole("heading", { level: 1, name: "Audit log" }),
  ).toBeVisible();
  const table = page.getByRole("region", { name: "Audit events table" });
  for (const action of [
    "invite.accepted",
    "key.created",
    "key.revoked",
    "login.succeeded",
  ])
    await expect(
      table.getByRole("cell", { name: action }).first(),
    ).toBeVisible();
  // Newest first: the revocation is above the creation.
  const actions = await table
    .locator("tbody tr td:nth-child(3)")
    .allTextContents();
  expect(actions.indexOf("key.revoked")).toBeLessThan(
    actions.indexOf("key.created"),
  );
  expect(await auditActions(request)).toEqual(
    expect.arrayContaining(["invite.accepted", "key.created", "key.revoked"]),
  );

  const text = await page.locator("body").innerText();
  for (const secret of ["aw_invite_TEST", "xxxxxxxx", MEMBER_PASSWORD])
    expect(text).not.toContain(secret);
});

test("an enterprise page lists only that enterprise's runs", async ({
  page,
  request,
}) => {
  const globex = await (async () => {
    await signInAsAdmin(page);
    await page.getByLabel("Name", { exact: true }).fill("Globex Labs");
    await page.getByLabel("Slug").fill("globex-labs");
    await page.getByRole("button", { name: "Create enterprise" }).click();
    await page
      .getByRole("link", { name: "Open it to invite its first member" })
      .click();
    await expect(page).toHaveURL(/\/admin\/enterprises\/([0-9a-f-]{36})$/);
    return /([0-9a-f-]{36})$/.exec(page.url())![1];
  })();
  const acmeRun = await registerEnterpriseRun(
    request,
    SEEDED_ENTERPRISE.enterpriseId,
    1,
  );
  const globexRun = await registerEnterpriseRun(request, globex, 2);

  await page.goto(`/admin/enterprises/${globex}`);
  const runs = page.getByRole("region", { name: /recent runs/i }).first();
  await expect(runs).toContainText(globexRun.slice(0, 8));
  await expect(runs).not.toContainText(acmeRun.slice(0, 8));
});

test("an unknown or malformed enterprise id is not found", async ({ page }) => {
  await signInAsAdmin(page);
  for (const id of ["not-a-uuid", "00000000-0000-4000-8000-0002000000ff"]) {
    const response = await page.goto(`/admin/enterprises/${id}`);
    expect(response?.status(), id).toBe(404);
  }
});
