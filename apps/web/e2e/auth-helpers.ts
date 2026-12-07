import {
  expect,
  type APIRequestContext,
  type Browser,
  type Page,
} from "@playwright/test";
import { SEEDED_ADMIN, seedInvite } from "./identity-control";

// Shared by the sign-in, admin and layout specs. Every credential is synthetic.

/** A password that meets the worker's 12-character minimum; obviously not a real one. */
export const MEMBER_PASSWORD = "member-password-TEST-1";

/** The links a member's navigation offers and an admin's extra ones (lib/routes.ts). */
export const MEMBER_NAV = [
  "Home",
  "Runs",
  "Analysis",
  "Compare",
  "Live",
  "Settings",
];
export const ADMIN_ONLY_NAV = [
  "Experiments",
  "Data quality",
  "Controls",
  "Admin",
];

export const mainNavigation = (page: Page) =>
  page.getByRole("navigation", { name: "Main navigation" });

/** A browser context with its own cookies, aimed at the auth web server. */
export async function newSignedOutPage(browser: Browser, baseURL: string) {
  const context = await browser.newContext({
    baseURL,
    permissions: ["clipboard-read", "clipboard-write"],
  });
  return { context, page: await context.newPage() };
}

/** Fills and submits the sign-in form; the caller asserts where it ends up. */
export async function submitSignIn(
  page: Page,
  email: string,
  password: string,
) {
  await page.getByLabel("Email").fill(email);
  await page.locator("#password").fill(password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
}

export async function signInAsAdmin(page: Page) {
  await page.goto("/login");
  await submitSignIn(page, SEEDED_ADMIN.email, SEEDED_ADMIN.password);
  await expect(page).toHaveURL(/\/admin$/);
}

/** Accepts an invite link path in `page` and leaves it signed in on Home. */
export async function acceptInvite(
  page: Page,
  invitePath: string,
  password = MEMBER_PASSWORD,
) {
  await page.goto(invitePath);
  await page.locator("#password").fill(password);
  await page.locator("#confirm-password").fill(password);
  await page.getByRole("button", { name: "Set password and sign in" }).click();
  await expect(page).toHaveURL(/\/$/);
  await expect(
    page.getByRole("heading", { level: 1, name: "Home" }),
  ).toBeVisible();
}

/** Seeds an invite for `email` in the fixture's enterprise and accepts it in `page`. */
export async function signUpMember(
  page: Page,
  request: APIRequestContext,
  email: string,
  enterpriseId?: string,
) {
  await acceptInvite(page, await seedInvite(request, email, enterpriseId));
}

/** Signs out through the account menu. */
export async function signOut(page: Page, email: string) {
  await page.getByRole("button", { name: `Account menu for ${email}` }).click();
  await page.getByRole("menuitem", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/login$/);
}

/**
 * Creates an enterprise through the new-enterprise flow with only a name and slug, leaving every
 * other chapter empty, and opens its page from the confirmation. Returns the enterprise's id.
 */
export async function createEnterpriseViaFlow(
  page: Page,
  name: string,
  slug: string,
): Promise<string> {
  await page.goto("/admin/enterprises/new");
  await page.getByLabel("Enterprise name").fill(name);
  await page.getByLabel("Slug", { exact: true }).fill(slug);
  for (let chapter = 0; chapter < 5; chapter += 1)
    await page.getByRole("button", { name: "Continue" }).click();
  await page.getByRole("button", { name: "Create enterprise" }).click();
  await page.getByRole("link", { name: `Open ${name}` }).click();
  await page.waitForURL(/\/admin\/enterprises\/[0-9a-f-]{36}$/);
  return /([0-9a-f-]{36})$/.exec(page.url())![1];
}
