import { expect, test, type Page } from "@playwright/test";
import {
  pageOverflow,
  seriousA11yViolations,
  unscrollableOverflow,
} from "./audit";
import {
  mainNavigation,
  MEMBER_NAV,
  signInAsAdmin,
  signUpMember,
} from "./auth-helpers";
import { resetAuthFixture, SEEDED_ENTERPRISE } from "./identity-control";
import { restoreSdkFixture, tamperSdkFixture } from "./sdk-fixture";

// Layout and accessibility of the sign-in, member Settings and admin pages at 390, 768,
// 1280 and 200% zoom (the auth-layout-* projects in playwright.config.ts): no page-level
// horizontal scroll, wide content only inside labelled regions, and no serious or critical
// axe-core finding (WCAG 2.x A/AA). Synthetic fixture accounts only.

test.beforeEach(async ({ request }) => resetAuthFixture(request));

async function expectFits(page: Page, name: string) {
  const { scrollWidth, clientWidth } = await pageOverflow(page);
  expect(
    scrollWidth,
    `${name}: the page scrolls sideways (${scrollWidth} > ${clientWidth} px)`,
  ).toBeLessThanOrEqual(clientWidth);
  expect(await unscrollableOverflow(page), name).toEqual([]);
  expect(await seriousA11yViolations(page), name).toEqual([]);
}

test("sign-in pages fit and pass the accessibility scan", async ({ page }) => {
  await page.goto("/login");
  // At 200% zoom the form may sit below the fold; it must be one scroll away, not cut off.
  const signIn = page.getByRole("button", { name: "Sign in", exact: true });
  await signIn.scrollIntoViewIfNeeded();
  await expect(signIn).toBeInViewport();
  await expectFits(page, "login");

  // The error state is the longest text the page shows.
  await page
    .getByLabel("Email")
    .fill("someone-with-a-long-address@a-long-enterprise-name.test");
  await page.locator("#password").fill("wrong-password-TEST");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(
    page.getByText("The email or password is incorrect."),
  ).toBeVisible();
  await expectFits(page, "login with error");

  await page.goto("/login?reason=suspended");
  await expectFits(page, "login suspended notice");
  await page.goto("/accept-invite?token=aw_invite_TEST_0001");
  await expectFits(page, "accept invite");
  await page.goto("/accept-invite");
  await expectFits(page, "incomplete invite");
});

test("member Settings fits, with the one-time key notice open", async ({
  page,
  request,
}) => {
  await signUpMember(
    page,
    request,
    "member-with-a-long-address@acme-research.test",
  );
  const navigation = mainNavigation(page);
  for (const name of MEMBER_NAV)
    await expect(
      navigation.getByRole("link", { name, exact: true }),
    ).toBeAttached();

  await page.goto("/settings");
  await expect(
    page.getByRole("heading", { level: 1, name: /settings/i }),
  ).toBeVisible();
  await expectFits(page, "settings account");

  await page.goto("/settings?view=keys");
  await expect(page.getByLabel("Key name")).toBeVisible();
  await expectFits(page, "settings keys empty");

  await page
    .getByLabel("Key name")
    .fill("a-long-descriptive-service-name-for-the-ci-pipeline");
  await page.getByRole("button", { name: "Create key" }).click();
  await expect(page.getByTestId("new-key-token")).toBeVisible();
  await expectFits(page, "settings keys with the new key notice");

  await page.getByRole("button", { name: "I have saved the key" }).click();
  await page.getByRole("button", { name: /^Revoke key / }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await expectFits(page, "settings revoke sheet");
});

test("member SDK tab fits, ready and with a damaged package", async ({
  page,
  request,
}) => {
  restoreSdkFixture();
  try {
    await signUpMember(
      page,
      request,
      "member-with-a-long-address@acme-research.test",
    );
    await page.goto("/settings?view=sdk");
    await expect(page.getByTestId("sdk-sha256")).toBeVisible();
    await expectFits(page, "settings sdk ready");

    // The longest unavailable text, and the tab without its download.
    tamperSdkFixture();
    await page.goto("/settings?view=sdk");
    await expect(
      page.getByText("does not match its manifest", { exact: false }),
    ).toBeVisible();
    await expectFits(page, "settings sdk integrity failure");
  } finally {
    restoreSdkFixture();
  }
});

test("admin pages fit, with the invite link notice open", async ({ page }) => {
  await signInAsAdmin(page);
  await expect(
    page.getByRole("heading", { level: 1, name: "Platform admin" }),
  ).toBeVisible();
  await expectFits(page, "admin enterprises");

  await page.goto(`/admin/enterprises/${SEEDED_ENTERPRISE.enterpriseId}`);
  await expect(
    page.getByRole("heading", { level: 1, name: SEEDED_ENTERPRISE.name }),
  ).toBeVisible();
  await expectFits(page, "admin enterprise");

  await page
    .getByLabel("Invitee's email")
    .fill("a-new-member-with-a-long-address@acme-research.test");
  await page.getByRole("button", { name: "Create invite" }).click();
  await expect(page.getByTestId("revealed-link")).toBeVisible();
  await expectFits(page, "admin enterprise with the invite link notice");

  await page.goto("/admin/audit");
  await expect(
    page.getByRole("heading", { level: 1, name: "Audit log" }),
  ).toBeVisible();
  await expectFits(page, "admin audit");
});
