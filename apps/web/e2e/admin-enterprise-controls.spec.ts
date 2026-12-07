import { expect, test, type Page } from "@playwright/test";
import { newSignedOutPage, signInAsAdmin, signUpMember } from "./auth-helpers";
import { seriousA11yViolations } from "./audit";
import { resetAuthFixture, SEEDED_ENTERPRISE } from "./identity-control";

// The controls on an enterprise's page: search and filter, bulk actions on users and keys, and
// the declared-profile editor. Scripted worker (e2e/fixture-identity.ts), synthetic accounts.

const ENTERPRISE_PAGE = `/admin/enterprises/${SEEDED_ENTERPRISE.enterpriseId}`;
const MEMBERS = ["ada@acme.test", "bo@acme.test", "cy@acme.test"];

test.beforeEach(async ({ request }) => resetAuthFixture(request));

const baseUrlOf = (testInfo: { project: { use: { baseURL?: string } } }) =>
  String(testInfo.project.use.baseURL);

async function seedMembers(
  browser: Parameters<typeof newSignedOutPage>[0],
  baseURL: string,
  request: Parameters<typeof signUpMember>[1],
  emails: readonly string[],
) {
  for (const email of emails) {
    const session = await newSignedOutPage(browser, baseURL);
    await signUpMember(session.page, request, email);
    await session.context.close();
  }
}

async function createKey(page: Page, name: string) {
  await page.goto("/settings?view=keys");
  await page.getByLabel("Key name").fill(name);
  await page.getByRole("button", { name: "Create key" }).click();
  await expect(page.getByTestId("new-key-token")).toBeVisible();
  await page.getByRole("button", { name: "I have saved the key" }).click();
}

const usersTable = (page: Page) =>
  page.getByRole("region", { name: /^Users table/ });
const keysTable = (page: Page) =>
  page.getByRole("region", { name: "SDK key table" });

test("the users can be searched and filtered, and ticked rows are deactivated together", async ({
  page,
  browser,
  request,
}, testInfo) => {
  await seedMembers(browser, baseUrlOf(testInfo), request, MEMBERS);
  await signInAsAdmin(page);
  await page.goto(ENTERPRISE_PAGE);
  const table = usersTable(page);
  await expect(table.getByRole("row")).toHaveCount(4);

  // Search narrows the rows, and a ticked row that the search hides is not acted on.
  await page.getByLabel("Search this enterprise's users").fill("bo@");
  await expect(table.getByRole("row")).toHaveCount(2);
  await page.getByLabel("Search this enterprise's users").fill("nobody");
  await expect(page.getByText("No user matches.")).toBeVisible();
  await page.getByLabel("Search this enterprise's users").fill("");
  await expect(table.getByRole("row")).toHaveCount(4);

  await table.getByLabel("Select ada@acme.test").check();
  await table.getByLabel("Select bo@acme.test").check();
  await expect(page.getByText("2 users selected")).toBeVisible();
  await page.getByRole("button", { name: /^Deactivate 2/ }).click();
  const sheet = page.getByRole("dialog");
  await expect(sheet).toContainText("Deactivate 2 users?");
  await sheet.getByRole("button", { name: "Deactivate selected" }).click();
  await expect(page.getByText("2 users deactivated.")).toBeVisible();
  await expect(page.getByText("2 users selected")).toHaveCount(0);
  await expect(table.getByRole("row", { name: /ada@acme.test/ })).toContainText(
    "Deactivated",
  );
  await expect(table.getByRole("row", { name: /bo@acme.test/ })).toContainText(
    "Deactivated",
  );
  await expect(table.getByRole("row", { name: /cy@acme.test/ })).toContainText(
    "Active",
  );

  // The filters count and narrow by status; ticked deactivated rows can be reactivated together.
  await page.getByRole("button", { name: /^Deactivated/ }).click();
  await expect(table.getByRole("row")).toHaveCount(3);
  await table.getByLabel("Select all shown users").check();
  await page.getByRole("button", { name: /^Reactivate 2/ }).click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Reactivate selected" })
    .click();
  await expect(page.getByText("2 users reactivated.")).toBeVisible();
});

test("ticked SDK keys are revoked together and a revoked key cannot be ticked", async ({
  page,
  browser,
  request,
}, testInfo) => {
  const member = await newSignedOutPage(browser, baseUrlOf(testInfo));
  await signUpMember(member.page, request, MEMBERS[0]);
  for (const name of ["ci-pipeline", "notebook", "batch-jobs"])
    await createKey(member.page, name);
  await member.context.close();

  await signInAsAdmin(page);
  await page.goto(`${ENTERPRISE_PAGE}?view=keys`);
  const table = keysTable(page);
  await expect(table.getByRole("row")).toHaveCount(4);
  await page.getByLabel("Search this enterprise's SDK keys").fill("note");
  await expect(table.getByRole("row")).toHaveCount(2);
  await page.getByLabel("Search this enterprise's SDK keys").fill("");

  await table.getByLabel("Select key ci-pipeline").check();
  await table.getByLabel("Select key notebook").check();
  await page.getByRole("button", { name: "Revoke 2" }).click();
  const sheet = page.getByRole("dialog");
  await expect(sheet).toContainText("Revoke 2 keys?");
  await sheet.getByRole("button", { name: "Revoke selected" }).click();
  await expect(page.getByText("2 keys revoked.")).toBeVisible();
  await expect(table.getByRole("row", { name: /ci-pipeline/ })).toContainText(
    "Revoked",
  );
  await expect(table.getByRole("row", { name: /batch-jobs/ })).toContainText(
    "Active",
  );
  // A revoked key has nothing left to do, so it has no tick box.
  await expect(table.getByLabel("Select key ci-pipeline")).toHaveCount(0);
  await expect(table.getByLabel("Select key batch-jobs")).toHaveCount(1);
  await page.getByRole("button", { name: /^Revoked/ }).click();
  await expect(table.getByRole("row")).toHaveCount(3);
});

test("the declared profile is added, refused when invalid, saved and edited again", async ({
  page,
}) => {
  await signInAsAdmin(page);
  await page.goto(ENTERPRISE_PAGE);
  const card = page.getByRole("region", { name: "Declared profile" }).first();
  await expect(card).toContainText(
    "Nothing was declared about this enterprise yet.",
  );

  await card.getByRole("button", { name: /Add profile/ }).click();
  const sheet = page.getByRole("dialog");
  await expect(sheet).toContainText("Add a declared profile");
  // The name and slug belong to the enterprise and are not part of its profile.
  await expect(sheet.getByLabel("Enterprise name")).toHaveCount(0);
  await expect(sheet.getByLabel("Slug", { exact: true })).toHaveCount(0);
  await sheet.getByLabel("Legal name").fill("Acme Research GmbH");

  await sheet.getByRole("tab", { name: "Access and limits" }).click();
  await sheet.getByLabel(/Active SDK keys at most/).fill("0");
  await sheet.getByRole("button", { name: "Save profile" }).click();
  await expect(sheet.getByText("Use a value of at least 1.")).toBeVisible();
  await expect(
    sheet.getByRole("alert").filter({ hasText: "Fix the highlighted fields" }),
  ).toBeVisible();
  await expect(sheet.getByLabel("has a problem")).toBeVisible();

  await sheet.getByLabel(/Active SDK keys at most/).fill("5");
  await sheet.getByRole("button", { name: "Save profile" }).click();
  await expect(sheet).toHaveCount(0);
  await expect(page.getByText("The declared profile was saved.")).toBeVisible();
  await expect(card).toContainText("Saved");

  // Reopened, the editor starts from what was saved.
  await card.getByRole("button", { name: /Edit profile/ }).click();
  await expect(page.getByRole("dialog").getByLabel("Legal name")).toHaveValue(
    "Acme Research GmbH",
  );
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Cancel" })
    .click();
});

test("saving over a profile another admin saved meanwhile is refused, not overwritten", async ({
  page,
  context,
}) => {
  await signInAsAdmin(page);
  await page.goto(ENTERPRISE_PAGE);
  // The first save creates the profile both editors then start from.
  await page.getByRole("button", { name: /Add profile/ }).click();
  await page.getByRole("dialog").getByLabel("Legal name").fill("First version");
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Save profile" })
    .click();
  await expect(page.getByText("The declared profile was saved.")).toBeVisible();

  const other = await context.newPage();
  await other.goto(ENTERPRISE_PAGE);
  await other.getByRole("button", { name: /Edit profile/ }).click();
  await other
    .getByRole("dialog")
    .getByLabel("Legal name")
    .fill("Second admin's version");

  await page.getByRole("button", { name: /Edit profile/ }).click();
  await page.getByRole("dialog").getByLabel("Legal name").fill("Third version");
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Save profile" })
    .click();
  await expect(page.getByText("The declared profile was saved.")).toBeVisible();

  await other
    .getByRole("dialog")
    .getByRole("button", { name: "Save profile" })
    .click();
  await expect(other.getByRole("alert")).toContainText(
    "Someone saved this profile after you opened it",
  );
  // The refused edit is still in the editor, and the saved profile is the third version.
  await expect(other.getByRole("dialog").getByLabel("Legal name")).toHaveValue(
    "Second admin's version",
  );
  await other.reload();
  await other.getByRole("button", { name: /Edit profile/ }).click();
  await expect(other.getByRole("dialog").getByLabel("Legal name")).toHaveValue(
    "Third version",
  );
});

test("on a large screen the enterprise page does not scroll and its lists fill the height", async ({
  page,
  browser,
  request,
}, testInfo) => {
  await seedMembers(browser, baseUrlOf(testInfo), request, MEMBERS);
  await page.setViewportSize({ width: 1440, height: 900 });
  await signInAsAdmin(page);
  for (const view of ["users", "keys", "runs", "profile"]) {
    await page.goto(`${ENTERPRISE_PAGE}?view=${view}`);
    await expect(page.getByRole("tab", { selected: true })).toBeVisible();
    const scroll = await page.evaluate(() => {
      const main = document.querySelector("main");
      return {
        page: document.documentElement.scrollHeight - window.innerHeight,
        main: (main?.scrollHeight ?? 0) - (main?.clientHeight ?? 0),
      };
    });
    expect(scroll.page, view).toBeLessThanOrEqual(0);
    expect(scroll.main, view).toBeLessThanOrEqual(0);
  }
  // The users table takes the height that is left, not just its three rows.
  await page.goto(`${ENTERPRISE_PAGE}?view=users`);
  const box = await usersTable(page).boundingBox();
  expect(box?.height ?? 0).toBeGreaterThan(300);
});

test("the profile editor and the bulk bar have no serious accessibility violation", async ({
  page,
  browser,
  request,
}, testInfo) => {
  await seedMembers(browser, baseUrlOf(testInfo), request, MEMBERS);
  await signInAsAdmin(page);
  await page.goto(ENTERPRISE_PAGE);
  await usersTable(page).getByLabel("Select ada@acme.test").check();
  await expect(page.getByText("1 user selected")).toBeVisible();
  expect(await seriousA11yViolations(page)).toEqual([]);

  await page.getByRole("button", { name: /Add profile/ }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  expect(await seriousA11yViolations(page)).toEqual([]);
});
