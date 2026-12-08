import { expect, test } from "@playwright/test";
import { signUpMember } from "./auth-helpers";
import { resetAuthFixture } from "./identity-control";

// The landing page a visitor without a session sees at `/` (proxy.ts serves /welcome there).
// It is static: it reads nothing from the worker and shows no recorded data.

test.beforeEach(async ({ request }) => resetAuthFixture(request));

test("a visitor without a session sees the landing page at the root address", async ({
  page,
}) => {
  await page.goto("/");
  await expect(page).toHaveURL(/\/$/);
  await expect(
    page.getByRole("heading", { level: 1, name: /See where your agent/ }),
  ).toBeVisible();
  for (const name of [
    /A slow run is not always a busy run/,
    /Follow one run through four stages/,
    /Numbers you can argue from/,
    /Record a first run/,
  ])
    await expect(page.getByRole("heading", { name })).toBeAttached();
  // No account is created here: every call to action leads to sign-in.
  const signIns = page.getByRole("link", { name: "Sign in" });
  expect(await signIns.count()).toBeGreaterThan(1);
  for (const link of await signIns.all())
    await expect(link).toHaveAttribute("href", "/login");
});

test("the landing page is also served at /welcome, and the app stays behind sign-in", async ({
  page,
  request,
}) => {
  await page.goto("/welcome");
  await expect(
    page.getByRole("heading", { level: 1, name: /See where your agent/ }),
  ).toBeVisible();
  const guarded = await request.get("/runs", { maxRedirects: 0 });
  expect(guarded.status()).toBe(307);
  expect(guarded.headers().location).toMatch(/\/login\?next=%2Fruns$/);
});

test("a signed-in member still gets the app at the root address", async ({
  page,
  request,
}) => {
  await signUpMember(page, request, "member@acme.test");
  await page.goto("/");
  await expect(
    page.getByRole("heading", { level: 1, name: "Home" }),
  ).toBeVisible();
  await expect(page.locator("[data-landing]")).toHaveCount(0);
});

test("with reduced motion the page is complete and still", async ({
  browser,
  baseURL,
}) => {
  const context = await browser.newContext({
    baseURL,
    reducedMotion: "reduce",
  });
  const page = await context.newPage();
  await page.goto("/");
  // All four stages are written out in the page, not hidden behind scrolling.
  for (const name of [
    "A step is submitted",
    "The model answers",
    "Retrieval looks things up",
    "A tool does real work",
  ])
    await expect(page.getByRole("heading", { name })).toBeVisible();
  const journey = page.locator("#measure");
  await expect(journey).toBeVisible();
  const { height, viewport } = await journey.evaluate((element) => ({
    height: element.getBoundingClientRect().height,
    viewport: window.innerHeight,
  }));
  // Not the tall pinned scene the motion version uses.
  expect(height).toBeLessThan(viewport * 3);
  await context.close();
});
