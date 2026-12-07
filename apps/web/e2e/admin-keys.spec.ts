import { expect, test, type Page } from "@playwright/test";
import {
  newSignedOutPage,
  signInAsAdmin,
  signUpMember,
  mainNavigation,
} from "./auth-helpers";
import {
  resetAuthFixture,
  seedEnterprise,
  SEEDED_ENTERPRISE,
} from "./identity-control";

// The platform-admin SDK keys page against the scripted worker (e2e/fixture-identity.ts) with
// web auth `required`. The scripted worker never records a key as used, so every active key
// here reads as never used. Accounts and keys are synthetic (`aw_live_TEST_*`).

test.beforeEach(async ({ request }) => resetAuthFixture(request));

const baseUrlOf = (testInfo: { project: { use: { baseURL?: string } } }) =>
  String(testInfo.project.use.baseURL);

async function createKey(page: Page, name: string) {
  await page.goto("/settings?view=keys");
  await page.getByLabel("Key name").fill(name);
  await page.getByRole("button", { name: "Create key" }).click();
  await expect(page.getByTestId("new-key-token")).toBeVisible();
  await page.getByRole("button", { name: "I have saved the key" }).click();
}

/**
 * Two enterprises, each with a member who creates keys through Settings: Acme has
 * `ci-pipeline`; Birch Labs has `batch-jobs` and `old-key`, which its member then revokes.
 */
async function seedKeys(
  browser: Parameters<typeof newSignedOutPage>[0],
  baseURL: string,
  request: Parameters<typeof signUpMember>[1],
) {
  const birchId = await seedEnterprise(request, "Birch Labs", "birch-labs");

  const acme = await newSignedOutPage(browser, baseURL);
  await signUpMember(acme.page, request, "ada@acme.test");
  await createKey(acme.page, "ci-pipeline");
  await acme.context.close();

  const birch = await newSignedOutPage(browser, baseURL);
  await signUpMember(birch.page, request, "bo@birch.test", birchId);
  await createKey(birch.page, "batch-jobs");
  await createKey(birch.page, "old-key");
  await birch.page.getByRole("button", { name: "Revoke key old-key" }).click();
  await birch.page
    .getByRole("dialog")
    .getByRole("button", { name: "Revoke key" })
    .click();
  await expect(
    birch.page.getByRole("button", { name: "Revoke key old-key" }),
  ).toHaveCount(0);
  await birch.context.close();
  return birchId;
}

test("an admin opens SDK keys from the sub-navigation and sees each key by prefix only", async ({
  page,
  browser,
  request,
}, testInfo) => {
  await seedKeys(browser, baseUrlOf(testInfo), request);
  await signInAsAdmin(page);
  await mainNavigation(page).getByRole("link", { name: "SDK keys" }).click();
  await expect(page).toHaveURL(/\/admin\/keys$/);
  await expect(
    page.getByRole("heading", { level: 1, name: "SDK keys" }),
  ).toBeVisible();
  await expect(
    mainNavigation(page).getByRole("link", { name: "SDK keys" }),
  ).toHaveAttribute("aria-current", "page");

  const summary = page.getByRole("region", { name: "SDK key summary" });
  await expect(summary).toContainText("3 in total");
  await expect(summary).toContainText("Active 2");
  await expect(summary).toContainText("Never used 2");
  await expect(summary).toContainText("Revoked 1");

  const table = page.getByRole("region", { name: /SDK keys table/ });
  const ci = table.getByRole("row", { name: /ci-pipeline/ });
  await expect(ci).toContainText("aw_live_TEST_000");
  await expect(ci).toContainText("Acme");
  await expect(ci).toContainText("ada@acme.test");
  await expect(ci).toContainText("Never used");
  await expect(ci).toContainText("Active");
  const old = table.getByRole("row", { name: /old-key/ });
  await expect(old).toContainText("Birch Labs");
  await expect(old).toContainText("bo@birch.test");
  await expect(old).toContainText("Revoked");
  // Only the visible prefix is ever rendered: the fixture's secrets end in a run of x.
  await expect(page.locator("body")).not.toContainText("xxxxxxxx");
});

test("search and filters narrow the table and the page says when nothing matches", async ({
  page,
  browser,
  request,
}, testInfo) => {
  await seedKeys(browser, baseUrlOf(testInfo), request);
  await signInAsAdmin(page);
  await page.goto("/admin/keys");
  const table = page.getByRole("region", { name: /SDK keys table/ });
  await expect(table.getByRole("row")).toHaveCount(4);

  await page.getByLabel("Search keys by name or prefix").fill("batch");
  await expect(table.getByRole("row", { name: /batch-jobs/ })).toBeVisible();
  await expect(table.getByRole("row")).toHaveCount(2);

  await page.getByLabel("Search keys by name or prefix").fill("");
  await page.getByRole("tab", { name: /^Revoked/ }).click();
  await expect(table.getByRole("row")).toHaveCount(2);
  await expect(table.getByRole("row", { name: /old-key/ })).toBeVisible();

  await page.getByRole("tab", { name: /^All/ }).click();
  await page.getByRole("combobox", { name: "Enterprise" }).click();
  await page.getByRole("option", { name: "Acme" }).click();
  await expect(table.getByRole("row")).toHaveCount(2);
  await expect(table.getByRole("row", { name: /ci-pipeline/ })).toBeVisible();

  await page.getByLabel("Search keys by name or prefix").fill("no-such-key");
  await expect(page.getByText("No keys match these filters")).toBeVisible();
  await page.getByRole("button", { name: "Clear filters" }).click();
  await expect(table.getByRole("row")).toHaveCount(4);
});

test("Manage opens the key's enterprise page, where revoking stays", async ({
  page,
  browser,
  request,
}, testInfo) => {
  const birchId = await seedKeys(browser, baseUrlOf(testInfo), request);
  await signInAsAdmin(page);
  await page.goto("/admin/keys");
  await page
    .getByRole("link", { name: "Manage key batch-jobs in Birch Labs" })
    .click();
  await expect(page).toHaveURL(new RegExp(`/admin/enterprises/${birchId}$`));
  await page.getByRole("tab", { name: /SDK keys/ }).click();
  await expect(
    page.getByRole("button", { name: "Revoke key batch-jobs" }),
  ).toBeVisible();
});

test("a platform with no keys says so rather than showing an empty table", async ({
  page,
}) => {
  await signInAsAdmin(page);
  await page.goto("/admin/keys");
  await expect(page.getByText("No SDK keys yet")).toBeVisible();
  await expect(
    page.getByRole("region", { name: /SDK keys table/ }),
  ).toHaveCount(0);
  await expect(
    page.getByRole("region", { name: "SDK key summary" }),
  ).toContainText("Active 0");
});

test("the status tabs, the sort and the cards view show the same keys", async ({
  page,
  browser,
  request,
}, testInfo) => {
  await seedKeys(browser, baseUrlOf(testInfo), request);
  await signInAsAdmin(page);
  await page.goto("/admin/keys");
  const table = page.getByRole("region", { name: /SDK keys table/ });

  await expect(page.getByRole("tab", { name: /^All/ })).toContainText("3");
  await expect(page.getByRole("tab", { name: /^Active/ })).toContainText("2");
  await expect(page.getByRole("tab", { name: /^Stale/ })).toContainText("2");
  await expect(page.getByRole("tab", { name: /^Revoked/ })).toContainText("1");
  await page.getByRole("tab", { name: /^Stale/ }).click();
  await expect(table.getByRole("row")).toHaveCount(3);
  await page.getByRole("tab", { name: /^All/ }).click();

  await page.getByRole("combobox", { name: "Sort by" }).click();
  await page.getByRole("option", { name: "Name A to Z" }).click();
  const names = await table.getByRole("rowheader").allInnerTexts();
  expect(names).toEqual([...names].sort((a, b) => a.localeCompare(b)));

  await page.getByRole("button", { name: "Cards" }).click();
  await expect(
    page.getByRole("region", { name: /SDK keys table/ }),
  ).toHaveCount(0);
  const cards = page.getByRole("list", { name: "SDK key cards" });
  await expect(cards.getByRole("listitem")).toHaveCount(3);
  const old = cards.getByRole("listitem").filter({ hasText: "old-key" });
  await expect(old).toContainText("Revoked");
  await expect(old).toContainText("Birch Labs");
  await expect(old).toContainText("aw_live_TEST_");
  await expect(page.locator("body")).not.toContainText("xxxxxxxx");
});

test("a member cannot open the SDK keys page", async ({
  browser,
  request,
}, testInfo) => {
  const { context, page } = await newSignedOutPage(
    browser,
    baseUrlOf(testInfo),
  );
  await signUpMember(
    page,
    request,
    "member@acme.test",
    SEEDED_ENTERPRISE.enterpriseId,
  );
  const response = await page.goto("/admin/keys");
  expect(response?.status()).toBe(404);
  await context.close();
});

test("at 390 pixels the table scrolls inside its region and the page does not scroll sideways", async ({
  page,
  browser,
  request,
}, testInfo) => {
  await seedKeys(browser, baseUrlOf(testInfo), request);
  await page.setViewportSize({ width: 390, height: 844 });
  await signInAsAdmin(page);
  await page.goto("/admin/keys");
  await expect(
    page.getByRole("region", { name: /SDK keys table/ }),
  ).toBeVisible();
  const overflow = await page.evaluate(
    () =>
      document.documentElement.scrollWidth -
      document.documentElement.clientWidth,
  );
  expect(overflow).toBeLessThanOrEqual(0);
});

test("the charts show new keys per week and when active keys were last used", async ({
  page,
  browser,
  request,
}, testInfo) => {
  await seedKeys(browser, baseUrlOf(testInfo), request);
  await signInAsAdmin(page);
  await page.goto("/admin/keys");

  for (const name of ["New keys per week", "When active keys were last used"]) {
    const region = page.getByRole("region", { name, exact: true });
    await expect(region.getByRole("img").first()).toHaveAttribute(
      "data-chart-ready",
      "true",
    );
  }
  // The scripted worker never records a key as used; the revoked key is not counted.
  await expect(
    page.getByRole("region", {
      name: "When active keys were last used",
      exact: true,
    }),
  ).toContainText("Never used: 2");
  await expect(
    page.getByRole("region", { name: "New keys per week", exact: true }),
  ).toContainText(/: 3\.$/);
});
