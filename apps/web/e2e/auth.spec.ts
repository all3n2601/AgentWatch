import { expect, test, type Page } from "@playwright/test";
import {
  acceptInvite,
  ADMIN_ONLY_NAV,
  mainNavigation,
  MEMBER_NAV,
  MEMBER_PASSWORD,
  newSignedOutPage,
  signInAsAdmin,
  signOut,
  signUpMember,
  submitSignIn,
} from "./auth-helpers";
import {
  expireAllSessions,
  refuseNextKeyCreation,
  registerEnterpriseRun,
  resetAuthFixture,
  SEEDED_ADMIN,
  SEEDED_ENTERPRISE,
  seedInvite,
} from "./identity-control";

// Web sign-in against the scripted worker (e2e/fixture-identity.ts) with web auth `required`.
// Accounts, passwords and tokens are synthetic. Each test starts from one admin and one
// enterprise; sessions live in cookies of the test's own browser context.

const MEMBER_EMAIL = "member@acme.test";

test.beforeEach(async ({ request }) => resetAuthFixture(request));

/** The login page's notice; Next also keeps an empty route announcer with role alert. */
const suspendedNotice = (page: Page) =>
  page.getByRole("alert").filter({ hasText: "suspended" });
const wrongCredentials = (page: Page) =>
  page.getByText("The email or password is incorrect.");

test.describe("signed out", () => {
  test("a page redirects to sign-in and remembers where the visitor was going", async ({
    page,
  }) => {
    await page.goto("/runs");
    await expect(page).toHaveURL(/\/login\?next=%2Fruns$/);
    await expect(
      page.getByRole("heading", { level: 1, name: "Sign in" }),
    ).toBeVisible();
  });

  test("the root address shows the landing page, with sign-in one click away", async ({
    page,
  }) => {
    await page.goto("/");
    await expect(page).toHaveURL(/\/$/);
    await expect(
      page.getByRole("heading", { level: 1, name: /See where your agent/ }),
    ).toBeVisible();
    await page.getByRole("link", { name: "Sign in" }).first().click();
    await expect(page).toHaveURL(/\/login$/);
  });

  test("an API route answers 401 instead of redirecting", async ({
    request,
  }) => {
    const response = await request.get("/api/live/runs", {
      maxRedirects: 0,
    });
    expect(response.status()).toBe(401);
  });

  test("a wrong password and an unknown email give the same generic error", async ({
    page,
  }) => {
    await page.goto("/login");
    await submitSignIn(page, SEEDED_ADMIN.email, "not-the-password-TEST");
    await expect(wrongCredentials(page)).toBeVisible();
    await expect(page).toHaveURL(/\/login$/);
    // The typed email stays, the password does not.
    await expect(page.getByLabel("Email")).toHaveValue(SEEDED_ADMIN.email);
    await expect(page.locator("#password")).toHaveValue("");

    await submitSignIn(page, "nobody@agentwatch.test", MEMBER_PASSWORD);
    await expect(wrongCredentials(page)).toBeVisible();
    await expect(page.locator("body")).not.toContainText(
      /not found|no such user|unknown/i,
    );
  });

  test("a suspended account is told why", async ({ page }) => {
    await page.goto("/login?reason=suspended");
    await expect(suspendedNotice(page)).toContainText(
      "This account or its enterprise is suspended. Contact your administrator.",
    );
  });
});

test.describe("invite acceptance", () => {
  test("signs the member in on Home with the member navigation only", async ({
    page,
    request,
  }) => {
    await signUpMember(page, request, MEMBER_EMAIL);
    await expect(page.getByText(SEEDED_ENTERPRISE.name).first()).toBeVisible();
    const navigation = mainNavigation(page);
    for (const name of MEMBER_NAV)
      await expect(
        navigation.getByRole("link", { name, exact: true }),
      ).toBeVisible();
    for (const name of ADMIN_ONLY_NAV)
      await expect(
        navigation.getByRole("link", { name, exact: true }),
      ).toHaveCount(0);
  });

  test("refuses mismatched and short passwords, and an invite used twice", async ({
    page,
    request,
    browser,
  }, testInfo) => {
    const invitePath = await seedInvite(request, MEMBER_EMAIL);
    await page.goto(invitePath);
    await page.locator("#password").fill(MEMBER_PASSWORD);
    await page.locator("#confirm-password").fill("a-different-password-TEST");
    await page
      .getByRole("button", { name: "Set password and sign in" })
      .click();
    await expect(
      page.getByText("The two passwords do not match."),
    ).toBeVisible();

    await page.locator("#password").fill("short");
    await page.locator("#confirm-password").fill("short");
    await page
      .getByRole("button", { name: "Set password and sign in" })
      .click();
    await expect(
      page.getByText("Use at least 12 characters for your password."),
    ).toBeVisible();

    await page.locator("#password").fill(MEMBER_PASSWORD);
    await page.locator("#confirm-password").fill(MEMBER_PASSWORD);
    await page
      .getByRole("button", { name: "Set password and sign in" })
      .click();
    await expect(page).toHaveURL(/\/$/);

    // The token is single use: a second browser gets the worker's refusal, not a session.
    const { context, page: second } = await newSignedOutPage(
      browser,
      String(testInfo.project.use.baseURL),
    );
    await second.goto(invitePath);
    await second.locator("#password").fill(MEMBER_PASSWORD);
    await second.locator("#confirm-password").fill(MEMBER_PASSWORD);
    await second
      .getByRole("button", { name: "Set password and sign in" })
      .click();
    await expect(
      second.getByText("Invite is invalid or expired"),
    ).toBeVisible();
    await expect(second).toHaveURL(/\/accept-invite/);
    await context.close();
  });

  test("a link with no token says it is incomplete", async ({ page }) => {
    await page.goto("/accept-invite");
    await expect(
      page.getByRole("heading", {
        level: 1,
        name: "This invite link is incomplete",
      }),
    ).toBeVisible();
  });
});

test.describe("member access", () => {
  test("opening the admin area or an admin-only page is not found, and admin APIs refuse", async ({
    page,
    request,
  }) => {
    await signUpMember(page, request, MEMBER_EMAIL);
    for (const path of [
      "/admin",
      "/admin/audit",
      "/controls",
      "/experiments",
    ]) {
      const response = await page.goto(path);
      expect(response?.status(), path).toBe(404);
      await expect(
        page.getByRole("heading", { level: 1, name: "Page not found" }),
        path,
      ).toBeVisible();
    }
    const api = await page.request.get("/api/experiments");
    expect(api.status()).toBe(403);
  });

  test("sees only the runs of their own enterprise", async ({
    page,
    request,
  }) => {
    const other = "00000000-0000-4000-8000-000200000009";
    const own = await registerEnterpriseRun(
      request,
      SEEDED_ENTERPRISE.enterpriseId,
      1,
    );
    const foreign = await registerEnterpriseRun(request, other, 2);
    const unassigned = await registerEnterpriseRun(request, null, 3);
    await signUpMember(page, request, MEMBER_EMAIL);
    const response = await page.request.get("/api/live/runs");
    expect(response.ok()).toBe(true);
    const listed = JSON.stringify(await response.json());
    expect(listed).toContain(own);
    expect(listed).not.toContain(foreign);
    expect(listed).not.toContain(unassigned);
    // An enterprise filter is an admin's tool: a member's value is not forwarded.
    const forged = await page.request.get(`/api/live/runs?enterprise=${other}`);
    expect(JSON.stringify(await forged.json())).not.toContain(foreign);
  });
});

test.describe("member run policy", () => {
  test("a member's run page reads the run's own policy and never the admin-only current policy", async ({
    page,
    request,
  }) => {
    const runId = await registerEnterpriseRun(
      request,
      SEEDED_ENTERPRISE.enterpriseId,
    );
    await signUpMember(page, request, MEMBER_EMAIL);
    const currentReads: string[] = [];
    page.on("request", (seen) => {
      if (new URL(seen.url()).pathname.startsWith("/api/policies/"))
        currentReads.push(seen.url());
    });
    // The scripted worker has no per-run policy route; the web route's own answer is stubbed.
    await page.route("**/api/live/runs/*/policy", (route) =>
      route.fulfill({
        json: {
          run_id: runId,
          target: "coding-agent",
          applicable: false,
          versions: [],
        },
      }),
    );
    await page.goto(`/runs/${runId}?tab=status`);
    const policy = page.getByRole("region", { name: "Concurrency policy" });
    await expect(policy).toContainText("Not an agent run");
    await expect(policy).toContainText("Not shown to enterprise accounts");
    await expect(policy).not.toContainText("Policy service unavailable");
    // A poll requests both routes together, so by the time the run's own policy is shown the
    // current-policy request would already have been made.
    expect(currentReads).toEqual([]);
  });
});

test.describe("member runs list", () => {
  test("a member is not told to tick saved runs to compare", async ({
    page,
    request,
  }) => {
    await registerEnterpriseRun(request, SEEDED_ENTERPRISE.enterpriseId);
    await signUpMember(page, request, MEMBER_EMAIL);
    await page.goto("/runs");
    await expect(
      page.getByText("Select a run to preview it", { exact: false }),
    ).toBeVisible();
    await expect(page.getByText("tick two saved runs")).toHaveCount(0);
  });
});

test.describe("signing out and sessions", () => {
  test("signing out clears access", async ({ page, request, context }) => {
    await signUpMember(page, request, MEMBER_EMAIL);
    await signOut(page, MEMBER_EMAIL);
    expect(await context.cookies()).toEqual([]);
    await page.goto("/settings");
    await expect(page).toHaveURL(/\/login\?next=%2Fsettings$/);
    const api = await page.request.get("/api/live/runs");
    expect(api.status()).toBe(401);
    // Going back in history does not bring the workspace back.
    await page.goBack();
    await page.goto("/runs");
    await expect(page).toHaveURL(/\/login/);
  });

  test("an expired session redirects to sign-in and keeps the destination", async ({
    page,
    request,
  }) => {
    await signUpMember(page, request, MEMBER_EMAIL);
    await expireAllSessions(request);
    await page.goto("/settings");
    await expect(page).toHaveURL(/\/login\?next=%2Fsettings$/);
    // Signing in again returns to where the visitor was going.
    await submitSignIn(page, MEMBER_EMAIL, MEMBER_PASSWORD);
    await expect(page).toHaveURL(/\/settings$/);
  });

  test("a member of a suspended enterprise is told why on the next page load", async ({
    page,
    request,
    browser,
  }, testInfo) => {
    await signUpMember(page, request, MEMBER_EMAIL);
    const { context, page: adminPage } = await newSignedOutPage(
      browser,
      String(testInfo.project.use.baseURL),
    );
    await signInAsAdmin(adminPage);
    await adminPage.goto(
      `/admin/enterprises/${SEEDED_ENTERPRISE.enterpriseId}`,
    );
    await adminPage.getByRole("button", { name: "Suspend enterprise" }).click();
    await adminPage
      .getByRole("dialog")
      .getByRole("button", { name: "Suspend enterprise" })
      .click();
    await expect(
      adminPage.getByRole("button", { name: "Reactivate enterprise" }),
    ).toBeVisible();
    await context.close();

    await page.goto("/runs");
    await expect(page).toHaveURL(/\/login\?reason=suspended$/);
    await expect(suspendedNotice(page)).toContainText("suspended");
  });
});

test.describe("redirect target", () => {
  const HOSTILE = [
    "//evil.test/phish",
    "https://evil.test/phish",
    "/\\evil.test",
    "javascript:alert(1)",
    "/\t/evil.test",
  ];

  test("a hostile next lands on the home page", async ({
    page,
    request,
    context,
  }) => {
    await signUpMember(page, request, MEMBER_EMAIL);
    for (const hostile of HOSTILE) {
      await context.clearCookies();
      await page.goto(`/login?next=${encodeURIComponent(hostile)}`);
      await submitSignIn(page, MEMBER_EMAIL, MEMBER_PASSWORD);
      await expect(page, hostile).toHaveURL(/^http:\/\/127\.0\.0\.1:\d+\/$/);
      await expect(
        page.getByRole("heading", { level: 1, name: "Home" }),
      ).toBeVisible();
    }
  });

  test("a same-site next is followed, and an admin lands on the admin area by default", async ({
    page,
    request,
    context,
  }) => {
    await signUpMember(page, request, MEMBER_EMAIL);
    await context.clearCookies();
    await page.goto(`/login?next=${encodeURIComponent("/settings?view=keys")}`);
    await submitSignIn(page, MEMBER_EMAIL, MEMBER_PASSWORD);
    await expect(page).toHaveURL(/\/settings\?view=keys$/);
    await context.clearCookies();
    await signInAsAdmin(page);
  });
});

test.describe("member SDK keys", () => {
  test("a new key's token is shown once, then only its prefix; revoking asks first", async ({
    page,
    request,
  }) => {
    await signUpMember(page, request, MEMBER_EMAIL);
    await page.goto("/settings?view=keys");
    await expect(page.getByText("No SDK keys yet")).toBeVisible();

    await page.getByLabel("Key name").fill("ci-pipeline");
    await page.getByRole("button", { name: "Create key" }).click();
    const token = page.getByTestId("new-key-token");
    await expect(token).toContainText("aw_live_TEST_");
    const secret = (await token.textContent()) ?? "";
    expect(secret.length).toBeGreaterThan(20);

    // Not in the URL, the storage or the cookies.
    expect(page.url()).not.toContain(secret);
    const stored = await page.evaluate(() =>
      JSON.stringify([localStorage, sessionStorage, document.cookie]),
    );
    expect(stored).not.toContain(secret);

    await page.getByRole("button", { name: "Copy key" }).click();
    await expect(
      page.getByRole("button", { name: "Copied", exact: true }),
    ).toBeVisible();

    await page.getByRole("button", { name: "I have saved the key" }).click();
    await expect(page.getByTestId("new-key-token")).toHaveCount(0);
    await page.reload();
    await expect(page.locator("body")).not.toContainText(secret);
    const row = page.getByRole("row", { name: /ci-pipeline/ });
    await expect(row).toContainText(secret.slice(0, 16));
    await expect(row).toContainText("never");

    // A refusal because the account was deactivated meanwhile is a general error, not a token
    // and not a complaint about the name.
    await refuseNextKeyCreation(request, "User is deactivated");
    await page.getByLabel("Key name").fill("batch-job");
    await page.getByRole("button", { name: "Create key" }).click();
    await expect(
      page.getByText(
        /account has been deactivated.*Contact your administrator/,
      ),
    ).toBeVisible();
    await expect(page.getByLabel("Key name")).not.toHaveAttribute(
      "aria-invalid",
      "true",
    );
    await expect(page.getByTestId("new-key-token")).toHaveCount(0);

    await page.getByRole("button", { name: "Revoke key ci-pipeline" }).click();
    const sheet = page.getByRole("dialog");
    await expect(sheet).toContainText("Revoke");
    await sheet.getByRole("button", { name: "Cancel" }).click();
    await expect(row).not.toContainText("Revoked");
    await page.getByRole("button", { name: "Revoke key ci-pipeline" }).click();
    await page
      .getByRole("dialog")
      .getByRole("button", { name: "Revoke key" })
      .click();
    await expect(
      page.getByText("Key “ci-pipeline” was revoked."),
    ).toBeVisible();
    await expect(row).toContainText("Revoked");
    await expect(
      page.getByRole("button", { name: "Revoke key ci-pipeline" }),
    ).toHaveCount(0);
  });

  test("an admin has no key manager in Settings", async ({ page }) => {
    await signInAsAdmin(page);
    await page.goto("/settings?view=keys");
    // The page rendered (this is not an error or sign-in page) and offers no key manager.
    await expect(
      page.getByRole("heading", { level: 1, name: /settings/i }),
    ).toBeVisible();
    await expect(page.getByLabel("Key name")).toHaveCount(0);
  });
});

test("a second browser signs up independently of the first", async ({
  page,
  request,
  browser,
}, testInfo) => {
  await signUpMember(page, request, MEMBER_EMAIL);
  const { context, page: other } = await newSignedOutPage(
    browser,
    String(testInfo.project.use.baseURL),
  );
  await other.goto("/runs");
  await expect(other).toHaveURL(/\/login\?next=%2Fruns$/);
  await acceptInvite(other, await seedInvite(request, "second@acme.test"));
  await expect(
    other.getByRole("button", { name: "Account menu for second@acme.test" }),
  ).toBeVisible();
  await context.close();
});

test("a member changes their password in Settings and their other browser is signed out", async ({
  page,
  request,
  browser,
}, testInfo) => {
  const NEW_PASSWORD = "changed-member-password-TEST-3";
  await signUpMember(page, request, MEMBER_EMAIL);
  const other = await newSignedOutPage(
    browser,
    String(testInfo.project.use.baseURL),
  );
  await other.page.goto("/login");
  await submitSignIn(other.page, MEMBER_EMAIL, MEMBER_PASSWORD);
  await expect(
    other.page.getByRole("heading", { level: 1, name: "Home" }),
  ).toBeVisible();

  await page.goto("/settings?view=account");
  const section = page.getByRole("region", { name: "Change password" });
  await section.getByLabel("Current password").fill("not-my-password-TEST");
  await section.getByLabel("New password", { exact: true }).fill(NEW_PASSWORD);
  await section.getByLabel("Confirm new password").fill(NEW_PASSWORD);
  await section.getByRole("button", { name: "Change password" }).click();
  await expect(section).toContainText("Your current password is incorrect.");
  await expect(section.getByLabel("Current password")).toHaveAttribute(
    "aria-invalid",
    "true",
  );

  await section.getByLabel("Current password").fill(MEMBER_PASSWORD);
  await section.getByLabel("New password", { exact: true }).fill(NEW_PASSWORD);
  await section.getByLabel("Confirm new password").fill(NEW_PASSWORD);
  await section.getByRole("button", { name: "Change password" }).click();
  await expect(section).toContainText(
    "Your password was changed. 1 other session was signed out; you stay signed in here.",
  );

  // This browser stays signed in; the other one is sent to sign-in, where only the new
  // password works.
  await page.goto("/runs");
  await expect(page).toHaveURL(/\/runs$/);
  await other.page.goto("/runs");
  await expect(other.page).toHaveURL(/\/login\?next=%2Fruns$/);
  await submitSignIn(other.page, MEMBER_EMAIL, MEMBER_PASSWORD);
  await expect(wrongCredentials(other.page)).toBeVisible();
  await submitSignIn(other.page, MEMBER_EMAIL, NEW_PASSWORD);
  await expect(other.page).toHaveURL(/\/runs$/);
  await other.context.close();
});
