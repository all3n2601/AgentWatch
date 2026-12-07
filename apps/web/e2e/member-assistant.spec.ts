import { expect, test } from "@playwright/test";
import { newSignedOutPage, signInAsAdmin, signUpMember } from "./auth-helpers";
import { resetAuthFixture } from "./identity-control";

// The Investigation Assistant beside every enterprise page. The scripted worker has no assistant
// endpoint configured, so the assistant is present but off; what is checked is where it is, how it
// opens, what a member is told, and that its route is open to a member and refuses nobody else.

test.beforeEach(async ({ request }) => resetAuthFixture(request));

const baseUrlOf = (testInfo: { project: { use: { baseURL?: string } } }) =>
  String(testInfo.project.use.baseURL);

const PAGES = ["/", "/runs", "/analysis", "/compare", "/live", "/settings"];

test("every enterprise page has the assistant: open on Home, a slim tab elsewhere, and a choice holds", async ({
  browser,
  request,
}, testInfo) => {
  const { context, page } = await newSignedOutPage(
    browser,
    baseUrlOf(testInfo),
  );
  await page.setViewportSize({ width: 1440, height: 900 });
  await signUpMember(page, request, "member@acme.test");
  for (const path of PAGES) {
    await page.goto(path);
    await expect(
      page.getByRole("complementary", { name: "Investigation Assistant" }),
      path,
    ).toBeVisible();
  }

  await page.goto("/");
  // Open on Home: its own heading and the chat box are there.
  await expect(
    page.getByRole("button", { name: "Collapse assistant" }),
  ).toBeVisible();
  await expect(page.getByRole("textbox")).toBeVisible();

  // A slim tab on the other pages, so they keep their width.
  await page.goto("/runs");
  const tab = page.getByRole("button", { name: /Investigation Assistant/ });
  await expect(tab).toHaveAttribute("aria-expanded", "false");
  await tab.click();
  await expect(
    page.getByRole("button", { name: "Collapse assistant" }),
  ).toBeVisible();
  // Moving to another page keeps what the member chose.
  await page.getByRole("link", { name: "Analysis", exact: true }).click();
  await expect(page).toHaveURL(/\/analysis$/);
  await expect(
    page.getByRole("button", { name: "Collapse assistant" }),
  ).toBeVisible();
  await context.close();
});

test("a member is told to ask their administrator, never which server settings to change", async ({
  browser,
  request,
}, testInfo) => {
  const { context, page } = await newSignedOutPage(
    browser,
    baseUrlOf(testInfo),
  );
  await page.setViewportSize({ width: 1440, height: 900 });
  await signUpMember(page, request, "member@acme.test");
  await page.goto("/");
  const rail = page.getByRole("complementary", {
    name: "Investigation Assistant",
  });
  await expect(rail).toContainText("Ask your AgentWatch administrator");
  await expect(rail).not.toContainText("AGENTWATCH_INSIGHTS");
  await expect(rail.getByRole("textbox")).toBeDisabled();
  await context.close();
});

test("the assistant route answers a member and nobody who is signed out, and says it is off", async ({
  browser,
  request,
}, testInfo) => {
  const { context, page } = await newSignedOutPage(
    browser,
    baseUrlOf(testInfo),
  );
  const signedOut = await page.request.get("/api/assistant");
  expect(signedOut.status()).toBe(401);

  await signUpMember(page, request, "member@acme.test");
  const status = await page.request.get("/api/assistant");
  expect(status.status()).toBe(200);
  expect(await status.json()).toMatchObject({ enabled: false });

  // A member is no longer refused: with no endpoint configured the answer is "not configured",
  // not "forbidden". The scope is chosen by the server from the session, so a request cannot ask
  // for the platform's.
  const asked = await page.request.post("/api/assistant", {
    data: {
      messages: [{ role: "user", content: "Which runs failed?" }],
      scope: "platform",
    },
  });
  expect(asked.status()).toBe(404);
  expect((await asked.json()).error).toMatch(/not configured/);
  await context.close();
});

test("the platform admin's pages do not get the member assistant", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await signInAsAdmin(page);
  await page.goto("/admin");
  await expect(
    page.getByRole("heading", { level: 1, name: "Enterprises" }),
  ).toBeVisible();
  await expect(
    page.getByRole("complementary", { name: "Investigation Assistant" }),
  ).toHaveCount(0);
});
