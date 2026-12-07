import { expect, test, type Page } from "@playwright/test";
import { mainNavigation, signInAsAdmin } from "./auth-helpers";
import { SEEDED_ENTERPRISE, resetAuthFixture } from "./identity-control";

// The platform admin's new-enterprise flow against the scripted worker (e2e/fixture-identity.ts)
// with web auth `required`. Every name, address and figure is synthetic.

test.beforeEach(async ({ request }) => resetAuthFixture(request));

const carryOn = (page: Page) =>
  page.getByRole("button", { name: "Continue" }).click();
const heading = (page: Page, name: string) =>
  expect(page.getByRole("heading", { level: 2, name })).toBeVisible();
const preview = (page: Page) =>
  page.locator('[aria-label="Preview of the enterprise"]');

test("an admin onboards an enterprise chapter by chapter and sees what was declared", async ({
  page,
}) => {
  await signInAsAdmin(page);
  await page.goto("/admin/enterprises/new");

  // 1. Company: the slug follows the name until it is written over.
  await heading(page, "Company");
  await page.getByLabel("Enterprise name").fill("Globex Labs");
  await expect(page.getByLabel("Slug", { exact: true })).toHaveValue(
    "globex-labs",
  );
  await page.getByLabel("Industry").fill("Biotech");
  await page.getByLabel("Plan").selectOption("pilot");
  await page.getByLabel("Country").fill("us");
  await expect(preview(page)).toContainText("Globex Labs");
  await expect(preview(page)).toContainText("Pilot");
  await carryOn(page);

  // 2. People: one contact and two people to invite.
  await heading(page, "People");
  const admin = page.getByRole("group", { name: "Primary admin" });
  await admin.getByLabel("Name").fill("Gina Admin");
  await admin.getByLabel("Email").fill("gina@globex.test");
  await page
    .getByLabel("People to invite")
    .fill("ann@globex.test, bo@globex.test");
  await expect(
    page.getByText("2 people will get an invite link."),
  ).toBeVisible();
  await carryOn(page);

  // 3. Infrastructure: one cluster of 4 nodes with 8 GPUs each is 32 GPUs.
  await heading(page, "Infrastructure");
  await page.getByRole("button", { name: "Add a cluster" }).click();
  const cluster = page.getByRole("group", { name: /^Cluster 1/ });
  await cluster.getByLabel("Cluster name").fill("train-a");
  await cluster.getByLabel("Nodes", { exact: true }).fill("4");
  await cluster.getByLabel("GPU model").fill("H100");
  await cluster.getByLabel("GPUs per node").fill("8");
  await cluster.getByLabel("Memory per GPU (GB)").fill("80");
  await expect(cluster).toContainText("32 GPUs in this cluster");
  await expect(preview(page)).toContainText("32");
  await expect(
    page.getByRole("button", { name: /^Infrastructure/ }),
  ).toContainText("1 cluster · 32 GPUs");
  await carryOn(page);

  // 4 and 5. Workloads and limits.
  await heading(page, "Workloads");
  await page.getByRole("button", { name: "Training" }).click();
  await expect(page.getByRole("button", { name: "Training" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await carryOn(page);
  await heading(page, "Access and limits");
  await page.getByLabel("Keep data for (days)").fill("90");
  await carryOn(page);

  // 6. Review, then create.
  await heading(page, "Review");
  await expect(
    page.getByRole("listitem").filter({
      has: page.getByRole("button", { name: "Edit Infrastructure" }),
    }),
  ).toContainText("1 cluster · 32 GPUs");
  await page.getByRole("button", { name: "Create enterprise" }).click();

  await expect(
    page.getByRole("heading", {
      name: "Enterprise “Globex Labs” was created.",
    }),
  ).toBeVisible();
  // One link per invitee, each shown once.
  await expect(page.getByTestId("revealed-link")).toHaveCount(2);
  await page.getByRole("link", { name: "Open Globex Labs" }).click();

  await page.getByRole("tab", { name: "Declared profile" }).click();
  const profile = page.getByRole("group", {
    name: /whole declared profile/,
  });
  await expect(profile).toContainText("Declared, not measured");
  await expect(profile).toContainText(
    "1 cluster, 32 GPUs on 4 nodes, 2,560 GB of GPU memory",
  );
  await expect(
    profile.getByRole("region", { name: /^Declared clusters table/ }),
  ).toContainText("train-a");
  await expect(profile).toContainText("Biotech");
  await expect(profile).toContainText("Gina Admin, gina@globex.test");
  await expect(profile).toContainText("Keep data for");

  // The list shows the declared GPUs, and the new enterprise's invitees are its users to come.
  await page.goto("/admin");
  const row = page
    .getByRole("region", { name: /^Enterprises table/ })
    .getByRole("row", { name: /Globex Labs/ });
  await expect(row).toContainText("32");
});

test("Continue is refused until the name and slug are valid, and says what to fix", async ({
  page,
}) => {
  await signInAsAdmin(page);
  await page.goto("/admin/enterprises/new");
  await carryOn(page);
  await expect(page.getByText("Enter the enterprise's name.")).toBeVisible();
  await heading(page, "Company");
  await page.getByLabel("Enterprise name").fill("Globex");
  await page.getByLabel("Slug", { exact: true }).fill("Not A Slug");
  await carryOn(page);
  await expect(page.getByText(/The slug must be/)).toBeVisible();
  await page.getByLabel("Slug", { exact: true }).fill("globex");
  await carryOn(page);
  await heading(page, "People");
});

test("a number that is not a number is flagged in its chapter and marks the storyboard", async ({
  page,
}) => {
  await signInAsAdmin(page);
  await page.goto("/admin/enterprises/new");
  await page.getByLabel("Enterprise name").fill("Globex");
  await carryOn(page);
  await carryOn(page);
  await page.getByRole("button", { name: "Add a cluster" }).click();
  const cluster = page.getByRole("group", { name: /^Cluster 1/ });
  await cluster.getByLabel("Cluster name").fill("bad");
  await cluster.getByLabel("Nodes", { exact: true }).fill("two");
  await cluster.getByLabel("GPUs per node").fill("8");
  await carryOn(page);
  await expect(cluster).toContainText("Enter a number");
  await heading(page, "Infrastructure");
  // Leaving the chapter by the storyboard shows it as needing a fix.
  await page.getByRole("button", { name: /^Company/ }).click();
  await expect(
    page.getByRole("button", { name: /^Infrastructure.*needs a fix/ }),
  ).toBeVisible();
});

test("the draft survives a reload and is dropped once the enterprise is created", async ({
  page,
}) => {
  await signInAsAdmin(page);
  await page.goto("/admin/enterprises/new");
  await page.getByLabel("Enterprise name").fill("Draft Co");
  await page.getByLabel("Industry").fill("Robotics");
  await carryOn(page);
  await page.reload();
  await heading(page, "People");
  await page.getByRole("button", { name: /^Company/ }).click();
  await expect(page.getByLabel("Enterprise name")).toHaveValue("Draft Co");
  await expect(page.getByLabel("Industry")).toHaveValue("Robotics");
  for (let chapter = 0; chapter < 5; chapter += 1) await carryOn(page);
  await page.getByRole("button", { name: "Create enterprise" }).click();
  await page.getByRole("link", { name: "Open Draft Co" }).click();
  await page.goto("/admin/enterprises/new");
  await expect(page.getByLabel("Enterprise name")).toHaveValue("");
});

test("a slug that is already taken sends the admin back to the company chapter", async ({
  page,
}) => {
  await signInAsAdmin(page);
  await page.goto("/admin/enterprises/new");
  await page.getByLabel("Enterprise name").fill("Another Acme");
  await page.getByLabel("Slug", { exact: true }).fill(SEEDED_ENTERPRISE.slug);
  for (let chapter = 0; chapter < 5; chapter += 1) await carryOn(page);
  await page.getByRole("button", { name: "Create enterprise" }).click();
  // Next.js adds a route announcer that is also an alert, so pick the one with the message.
  await expect(
    page.getByRole("alert").filter({ hasText: /slug/i }),
  ).toBeVisible();
  await heading(page, "Company");
  await page.getByLabel("Slug", { exact: true }).fill("another-acme");
  for (let chapter = 0; chapter < 5; chapter += 1) await carryOn(page);
  await page.getByRole("button", { name: "Create enterprise" }).click();
  await expect(
    page.getByRole("heading", { name: /was created/ }),
  ).toBeVisible();
});

test("Review lists each chapter with a way back, and Back steps one chapter", async ({
  page,
}) => {
  await signInAsAdmin(page);
  await page.goto("/admin/enterprises/new");
  await page.getByLabel("Enterprise name").fill("Globex");
  for (let chapter = 0; chapter < 5; chapter += 1) await carryOn(page);
  await heading(page, "Review");
  await page.getByRole("button", { name: "Edit Infrastructure" }).click();
  await heading(page, "Infrastructure");
  await page.getByRole("button", { name: "Back" }).click();
  await heading(page, "People");
});

test("at 390 pixels the flow fits without sideways scrolling", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await signInAsAdmin(page);
  await page.goto("/admin/enterprises/new");
  await heading(page, "Company");
  const overflow = await page.evaluate(
    () =>
      document.documentElement.scrollWidth -
      document.documentElement.clientWidth,
  );
  expect(overflow).toBeLessThanOrEqual(0);
  await expect(
    mainNavigation(page).getByRole("link", { name: "Enterprises" }),
  ).toBeVisible();
});

test("a signed-out visitor is sent to sign in instead of seeing the flow", async ({
  browser,
}, testInfo) => {
  const context = await browser.newContext({
    baseURL: String(testInfo.project.use.baseURL),
  });
  const page = await context.newPage();
  const response = await page.goto("/admin/enterprises/new");
  // Signed out, the page sends the visitor to sign in rather than showing the flow.
  expect(response?.url()).toMatch(/\/login/);
  await context.close();
});
