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

test("the summary lists only the states that have enterprises, and quiet enterprises go in one sentence", async ({
  page,
}) => {
  await signInAsAdmin(page);
  await page.goto("/admin/overview");

  const summary = page.getByRole("region", { name: "Platform summary" });
  await expect(summary).toContainText("Need help");
  // No row of zeros, and what needs attention is the list below, not a fourth cell.
  await expect(summary).not.toContainText(/Healthy 0|Suspended 0/);
  await expect(
    summary.getByRole("heading", { name: "Needs attention" }),
  ).toHaveCount(0);
  await expect(
    page.getByRole("region", { name: "Needs attention" }),
  ).toContainText(/\d+ open/);

  const shares = page.getByRole("region", { name: "Share of runs" });
  await expect(shares).toContainText("Cedar Works");
  await expect(shares).toContainText("recorded no runs in these weeks");
});

test("the weekly chart has a table that carries every value and no unassigned card is shown", async ({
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

  await expect(
    page.getByRole("region", { name: "Unassigned history" }),
  ).toHaveCount(0);

  await expect(
    page.getByRole("region", { name: "Recent admin activity" }),
  ).toBeVisible();
});

test("the weekly, activity and outcome charts are drawn, and their numbers are in tables", async ({
  page,
}) => {
  await signInAsAdmin(page);
  await page.goto("/admin/overview");

  for (const name of [
    "Runs per week by enterprise",
    "Activity by enterprise",
    "How runs ended",
  ]) {
    const region = page.getByRole("region", { name, exact: true });
    const chart = region.getByRole("img").first();
    await expect(chart).toHaveAttribute("data-chart-ready", "true");
    await expect(chart.locator("svg")).toBeVisible();
  }

  const activity = page.getByRole("region", {
    name: "Activity by enterprise",
    exact: true,
  });
  await activity.getByText("Show the numbers").click();
  // Cedar Works runs 21, 18, 25, 22 and 20 over the five weeks.
  await expect(
    activity.getByRole("row", { name: /Cedar Works/ }),
  ).toContainText("106");

  const outcomes = page.getByRole("region", {
    name: "How runs ended",
    exact: true,
  });
  await expect(outcomes).toContainText("of the runs that ended failed");
  await outcomes.getByText("Show the numbers").click();
  await expect(outcomes.getByRole("table")).toContainText("Failed share");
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
