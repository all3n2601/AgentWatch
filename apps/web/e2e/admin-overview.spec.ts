import { expect, test } from "@playwright/test";
import { signInAsAdmin, mainNavigation } from "./auth-helpers";
import { resetAuthFixture, setAnalysisMode } from "./identity-control";

// The platform-admin Overview against the scripted worker (e2e/fixture-identity.ts) with web auth
// `required`. The companies and counts come from e2e/fixtures/admin-analysis.ts and are synthetic.

test.beforeEach(async ({ request }) => resetAuthFixture(request));

test("an admin opens the overview from the sidebar and follows an enterprise that needs attention", async ({
  page,
}) => {
  await signInAsAdmin(page);
  await page.goto("/admin");
  await mainNavigation(page).getByRole("link", { name: "Overview" }).click();
  await expect(page).toHaveURL(/\/admin\/overview$/);
  await expect(
    page.getByRole("heading", { level: 1, name: "Overview", exact: true }),
  ).toBeVisible();
  await expect(
    mainNavigation(page).getByRole("link", { name: "Overview" }),
  ).toHaveAttribute("aria-current", "page");

  const attention = page.getByRole("region", { name: "Needs attention" });
  await expect(attention).toContainText("Birch Labs");
  await expect(attention).toContainText("Stuck before first run");
  await expect(attention).toContainText("Cedar Works");
  await attention
    .getByRole("link", { name: "Open enterprise Birch Labs" })
    .click();
  await expect(page).toHaveURL(/\/admin\/enterprises\//);
});

test("the weekly chart has a table that carries every value and the unassigned runs stay separate", async ({
  page,
}) => {
  await signInAsAdmin(page);
  await page.goto("/admin/overview");

  const weekly = page.getByRole("region", {
    name: "Runs per week by enterprise",
    exact: true,
  });
  await weekly.getByText("Show the numbers").click();
  await expect(weekly.getByRole("table")).toBeVisible();
  await expect(weekly).toContainText("Week ending");
  await expect(weekly).toContainText("Cedar Works");

  await expect(
    page.getByRole("region", { name: "Share of runs" }),
  ).toContainText("Cedar Works");

  const unassigned = page.getByRole("region", { name: "Unassigned history" });
  await expect(unassigned).toContainText("Unassigned");
  await expect(unassigned.getByRole("link")).toBeVisible();

  await expect(
    page.getByRole("region", { name: "Recent admin activity" }),
  ).toBeVisible();
});

test("an empty platform shows empty states, not zeros or errors", async ({
  page,
  request,
}) => {
  await setAnalysisMode(request, "empty");
  await signInAsAdmin(page);
  await page.goto("/admin/overview");
  await expect(
    page.getByRole("region", { name: "Needs attention" }),
  ).toContainText("Nothing needs attention");
  await expect(
    page.getByRole("region", { name: "Runs per week by enterprise" }),
  ).toContainText("No runs in these weeks");
});

test("when the analysis cannot be read, the overview says so and still loads the rest", async ({
  page,
  request,
}) => {
  await setAnalysisMode(request, "down");
  await signInAsAdmin(page);
  await page.goto("/admin/overview");
  await expect(
    page.getByRole("heading", { level: 1, name: "Overview", exact: true }),
  ).toBeVisible();
  const attention = page.getByRole("region", { name: "Needs attention" });
  await expect(attention.getByRole("status")).toContainText(
    "could not be read",
  );
  await expect(attention).not.toContainText("Nothing needs attention");
  await expect(
    page.getByRole("region", { name: "Recent admin activity" }),
  ).toBeVisible();
});
