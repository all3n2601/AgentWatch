import { expect, test } from "@playwright/test";
import { newSignedOutPage, signInAsAdmin, signUpMember } from "./auth-helpers";
import { resetAuthFixture, setAnalysisMode } from "./identity-control";

// The platform-admin analyses (Customer health, Server load) against the scripted worker
// (e2e/fixture-identity.ts) with web auth `required`. The companies, tasks and counts come from
// e2e/fixtures/admin-analysis.ts and are synthetic.

test.beforeEach(async ({ request }) => resetAuthFixture(request));

test("an admin reads who needs help, each journey, activity and the rules", async ({
  page,
}) => {
  await signInAsAdmin(page);
  await page
    .getByRole("navigation", { name: "Admin sections" })
    .getByRole("link", { name: "Customer health" })
    .click();
  await expect(
    page.getByRole("heading", { level: 1, name: "Customer health" }),
  ).toBeVisible();
  await expect(page.locator('[data-slot="analysis-answer"]')).toHaveText(
    "2 of 5 companies need help now: 1 is stuck before a first run, and Cedar Works is failing more than usual; 2 of 5 run every week.",
  );

  const table = page.getByRole("table", { name: /Companies by status/ });
  const birch = table.getByRole("row", { name: /Birch Labs/ });
  await expect(birch).toContainText("Stuck before first run");
  await expect(birch).toContainText("rule R6");
  await expect(birch).toContainText(
    "Walk them through their first run with the record-a-run example.",
  );
  await expect(
    table.getByRole("row", { name: /Delta Analytics/ }),
  ).toContainText("Healthy, key risk");
  await expect(
    table.getByRole("row", { name: /Unassigned \(platform producers\)/ }),
  ).toContainText("Healthy");

  await page.getByRole("tab", { name: "Journeys" }).click();
  await expect(
    page.getByText(
      "3 of 5 companies have reached a first run, typically 24 hours after their SDK key was made.",
    ),
  ).toBeVisible();
  await expect(
    page.getByRole("list", { name: "Birch Labs's journey" }),
  ).toContainText("Birch Labs has not reached “First run” yet.");

  await page.getByRole("tab", { name: "Activity" }).click();
  const activity = page.getByRole("table", {
    name: "Run activity per company this week and last week",
  });
  await expect(
    activity.getByRole("row", { name: /Cedar Works/ }),
  ).toContainText("45% (9 of 20)");
  await expect(
    page.getByText(/refreshed at most every 5 minutes/),
  ).toBeVisible();

  await page.getByRole("tab", { name: "Why this status?" }).click();
  await expect(page).toHaveURL(/\/admin\/health\?view=rules$/);
  const rules = page.getByRole("region", { name: "Why this status?" });
  for (const rule of ["R1", "R6", "R8", "R11", "F"])
    await expect(rules.getByText(rule, { exact: true })).toBeVisible();

  // The open tab is kept in the URL, so a reload shows the same view.
  await page.reload();
  await expect(
    page.getByRole("tab", { name: "Why this status?" }),
  ).toHaveAttribute("aria-selected", "true");
});

test("an admin reads server load by keyboard and sees the storage estimate labelled", async ({
  page,
}) => {
  await signInAsAdmin(page);
  await page.goto("/admin/load");
  await expect(
    page.getByRole("heading", { level: 1, name: "Server load" }),
  ).toBeVisible();
  await expect(
    page.getByText(
      /^The server stored 120,000 reports on 3 days in the last 90 days/,
    ),
  ).toBeVisible();
  await expect(page.getByText(/This is volume, not strain/)).toBeVisible();

  const daily = page.getByRole("group", { name: /Reports received per day/ });
  const days = daily.getByRole("img");
  await days.first().focus();
  await expect(page.locator("#daily-readout")).toContainText(
    /the server received 20,000 reports from 10 runs/,
  );
  await page.keyboard.press("ArrowRight");
  await expect(page.locator("#daily-readout")).toContainText(
    "the server received no reports.",
  );
  await page.keyboard.press("End");
  await expect(days.last()).toBeFocused();
  await expect(page.locator("#daily-readout")).toContainText(
    /the server received 10,000 reports/,
  );

  await page.getByRole("tab", { name: "Senders and bursts" }).click();
  await expect(
    page.getByText(
      "Unassigned (platform producers) sent 92% of the 120,000 reports.",
    ),
  ).toBeVisible();
  await expect(
    page
      .getByRole("region", { name: "Bursts: the busiest minutes" })
      .getByText(
        "12 runs of synthetic-sweep-a and 8 runs of synthetic-sweep-b",
        { exact: true },
      ),
  ).toBeVisible();

  await page.getByRole("tab", { name: "Storage" }).click();
  await expect(
    page.getByRole("listitem").filter({ hasText: "a typical week adds" }),
  ).toContainText("estimate");
  const chart = page.getByRole("group", {
    name: /Stored report payload in megabytes/,
  });
  await expect(chart).toBeVisible();
  await chart.getByRole("img").first().focus();
  await page.keyboard.press("ArrowRight");
  await expect(page.locator("#storage-readout")).toContainText(
    /120 megabytes of payload stored that week, 210 megabytes in all by its end/,
  );
});

test("empty history is shown as empty, not as an outage", async ({
  page,
  request,
}) => {
  await setAnalysisMode(request, "empty");
  await signInAsAdmin(page);
  await page.goto("/admin/health");
  await expect(page.getByText("No companies yet")).toBeVisible();
  await page.goto("/admin/load");
  await expect(page.getByText("No reports received yet")).toBeVisible();
  await expect(page.getByText(/unavailable/i)).toHaveCount(0);
});

test("an unavailable analysis says so and is not shown as no data", async ({
  page,
  request,
}) => {
  await setAnalysisMode(request, "down");
  await signInAsAdmin(page);
  await page.goto("/admin/health");
  await expect(page.getByText("Customer health unavailable")).toBeVisible();
  await expect(
    page.getByText(/This is not the same as having no companies\./),
  ).toBeVisible();
  await page.goto("/admin/load");
  await expect(page.getByText("Server load unavailable")).toBeVisible();
  await expect(
    page.getByText(/This is not the same as no reports\./),
  ).toBeVisible();
  await expect(page.getByText("No reports received yet")).toHaveCount(0);
});

test("run times the worker could not read in time are Unavailable, the rest is shown", async ({
  page,
  request,
}) => {
  await setAnalysisMode(request, "no-run-times");
  await signInAsAdmin(page);
  await page.goto("/admin/health?view=activity");
  // The page's own answer is about status, not run times; the Activity panel says why its run
  // times are missing.
  await expect(
    page.getByRole("region", {
      name: "Activity of companies that have keys or runs",
    }),
  ).toContainText(
    "Typical run times could not be read in time, so they show as Unavailable; every other figure was read.",
  );
  const cedar = page
    .getByRole("table", {
      name: "Run activity per company this week and last week",
    })
    .getByRole("row", { name: /Cedar Works/ });
  await expect(cedar).toContainText("45% (9 of 20)");
  await expect(cedar).toContainText("Unavailable");
  await expect(cedar).toContainText("could not be read in time");
  await expect(page.getByText("Customer health unavailable")).toHaveCount(0);
});

test("a member cannot open either analysis", async ({
  browser,
  request,
}, testInfo) => {
  const { context, page } = await newSignedOutPage(
    browser,
    String(testInfo.project.use.baseURL),
  );
  await signUpMember(page, request, "member@acme.test");
  for (const path of ["/admin/health", "/admin/load"]) {
    const response = await page.goto(path);
    expect(response?.status(), path).toBe(404);
  }
  await context.close();
});

test("at 390 pixels the status table stacks and nothing scrolls sideways", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await signInAsAdmin(page);
  for (const path of ["/admin/health", "/admin/load?view=storage"]) {
    await page.goto(path);
    await expect(page.locator('[data-slot="analysis-answer"]')).toBeVisible();
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth,
    );
    expect(overflow, path).toBeLessThanOrEqual(0);
  }
  await page.goto("/admin/health");
  const status = page
    .getByRole("row", { name: /Birch Labs/ })
    .locator('td[data-label="Status"]');
  await expect(status).toHaveCSS("display", "block");
});
