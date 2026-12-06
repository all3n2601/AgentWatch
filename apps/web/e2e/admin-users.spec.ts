import {
  expect,
  test,
  type APIRequestContext,
  type Browser,
  type Page,
} from "@playwright/test";
import { newSignedOutPage, signInAsAdmin, signUpMember } from "./auth-helpers";
import {
  SEEDED_ADMIN,
  SEEDED_ENTERPRISE,
  resetAuthFixture,
  seedEnterprise,
} from "./identity-control";

// The platform-admin Users page against the scripted worker (e2e/fixture-identity.ts) with web
// auth `required`. Every account is synthetic. The fixture has no control to make the users
// read fail, so the unavailable state is covered by the loader and view unit tests.

const ADA = "ada@acme.test";
const BO = "bo@birch.test";

test.beforeEach(async ({ request }) => resetAuthFixture(request));

/** Accepts an invite for `email` in a throwaway browser context, so the admin stays signed in. */
async function seedMember(
  browser: Browser,
  request: APIRequestContext,
  baseURL: string,
  email: string,
  enterpriseId: string,
) {
  const { context, page } = await newSignedOutPage(browser, baseURL);
  await signUpMember(page, request, email, enterpriseId);
  await context.close();
}

/** Acme has Ada; a second enterprise, Birch Labs, has Bo. */
async function seedUsers(
  browser: Browser,
  request: APIRequestContext,
  baseURL: string,
) {
  const birch = await seedEnterprise(request, "Birch Labs", "birch-labs");
  await seedMember(
    browser,
    request,
    baseURL,
    ADA,
    SEEDED_ENTERPRISE.enterpriseId,
  );
  await seedMember(browser, request, baseURL, BO, birch);
}

const usersTable = (page: Page) =>
  page.getByRole("region", { name: /^Users table/ });

test("an admin opens Users from the sub-navigation and sees every user with their enterprise", async ({
  page,
  browser,
  request,
}, testInfo) => {
  await seedUsers(browser, request, String(testInfo.project.use.baseURL));
  await signInAsAdmin(page);
  await page
    .getByRole("navigation", { name: "Admin sections" })
    .getByRole("link", { name: "Users" })
    .click();
  await expect(page).toHaveURL(/\/admin\/users$/);
  await expect(
    page.getByRole("heading", { level: 1, name: "Users" }),
  ).toBeVisible();
  await expect(
    page
      .getByRole("navigation", { name: "Admin sections" })
      .getByRole("link", { name: "Users" }),
  ).toHaveAttribute("aria-current", "page");

  const totals = page.getByRole("list", { name: "User totals" });
  await expect(totals).toContainText("3");
  await expect(totals).toContainText("platform admins");

  const table = usersTable(page);
  await expect(
    table.getByRole("row", { name: new RegExp(SEEDED_ADMIN.email) }),
  ).toContainText("Platform");
  await expect(table.getByRole("row", { name: new RegExp(ADA) })).toContainText(
    "Acme Research",
  );
  await expect(table.getByRole("row", { name: new RegExp(BO) })).toContainText(
    "Birch Labs",
  );
  await expect(table.getByRole("row", { name: new RegExp(BO) })).toContainText(
    "Active",
  );
  await expect(page.getByText("3 users")).toBeVisible();
});

test("search and filters narrow the list, and clearing them restores it", async ({
  page,
  browser,
  request,
}, testInfo) => {
  await seedUsers(browser, request, String(testInfo.project.use.baseURL));
  await signInAsAdmin(page);
  await page.goto("/admin/users");
  const table = usersTable(page);

  await page.getByLabel("Search users by email").fill("birch");
  await expect(table.getByRole("row", { name: new RegExp(BO) })).toBeVisible();
  await expect(table.getByRole("row", { name: new RegExp(ADA) })).toHaveCount(
    0,
  );
  await expect(page.getByText("1 of 3 users match the filters")).toBeVisible();

  await page.getByLabel("Search users by email").fill("nobody@");
  await expect(page.getByText("No users match these filters")).toBeVisible();
  await expect(usersTable(page)).toHaveCount(0);
  await page.getByRole("button", { name: "Clear filters" }).click();
  await expect(table.getByRole("row", { name: new RegExp(ADA) })).toBeVisible();

  await page.getByRole("combobox", { name: "Enterprise" }).click();
  await page.getByRole("option", { name: "Acme Research" }).click();
  await expect(table.getByRole("row", { name: new RegExp(ADA) })).toBeVisible();
  await expect(table.getByRole("row", { name: new RegExp(BO) })).toHaveCount(0);

  await page.getByRole("combobox", { name: "Enterprise" }).click();
  await page.getByRole("option", { name: "Platform" }).click();
  await page.getByRole("combobox", { name: "Role" }).click();
  await page.getByRole("option", { name: "Member" }).click();
  await expect(page.getByText("No users match these filters")).toBeVisible();
});

test("Manage opens the user's enterprise page, where deactivate and reset live", async ({
  page,
  browser,
  request,
}, testInfo) => {
  await seedUsers(browser, request, String(testInfo.project.use.baseURL));
  await signInAsAdmin(page);
  await page.goto("/admin/users");
  await usersTable(page)
    .getByRole("link", { name: `Manage ${ADA} on the enterprise page` })
    .click();
  await expect(page).toHaveURL(
    new RegExp(`/admin/enterprises/${SEEDED_ENTERPRISE.enterpriseId}$`),
  );
  await expect(
    page.getByRole("heading", { level: 1, name: SEEDED_ENTERPRISE.name }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: `Deactivate ${ADA}` }),
  ).toBeVisible();
});

test("with only the platform admin the page lists them and offers no enterprise page", async ({
  page,
}) => {
  await signInAsAdmin(page);
  await page.goto("/admin/users");
  const row = usersTable(page).getByRole("row", {
    name: new RegExp(SEEDED_ADMIN.email),
  });
  await expect(row).toContainText("Platform admin");
  await expect(row).toContainText("Platform account");
  await expect(row.getByRole("link")).toHaveCount(0);
});

test("a member cannot open the page", async ({
  browser,
  request,
}, testInfo) => {
  const { context, page } = await newSignedOutPage(
    browser,
    String(testInfo.project.use.baseURL),
  );
  await signUpMember(page, request, ADA);
  const response = await page.goto("/admin/users");
  expect(response?.status()).toBe(404);
  await context.close();
});

test("at 390 pixels the table scrolls inside its region and the page does not", async ({
  page,
  browser,
  request,
}, testInfo) => {
  await seedUsers(browser, request, String(testInfo.project.use.baseURL));
  await page.setViewportSize({ width: 390, height: 844 });
  await signInAsAdmin(page);
  await page.goto("/admin/users");
  await expect(usersTable(page)).toBeVisible();
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - window.innerWidth,
  );
  expect(overflow).toBeLessThanOrEqual(0);
});
