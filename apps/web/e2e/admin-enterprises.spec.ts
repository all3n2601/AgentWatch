import { expect, test, type Page } from "@playwright/test";
import { signInAsAdmin } from "./auth-helpers";
import { resetAuthFixture, seedEnterprise } from "./identity-control";

// The platform-admin Enterprises list against the scripted worker (e2e/fixture-identity.ts) with
// web auth `required`. Acme Research is seeded; Birch Labs and Cedar Works are added here. None
// has a run or a key, so each reads as never recorded with no active key. All synthetic.

test.beforeEach(async ({ request }) => resetAuthFixture(request));

const enterprisesTable = (page: Page) =>
  page.getByRole("region", { name: /^Enterprises table/ });

async function seedList(request: Parameters<typeof seedEnterprise>[0]) {
  await seedEnterprise(request, "Birch Labs", "birch-labs");
  await seedEnterprise(request, "Cedar Works", "cedar-works");
}

test("the page opens with a summary, status tabs and every enterprise by name", async ({
  page,
  request,
}) => {
  await seedList(request);
  await signInAsAdmin(page);
  await page.goto("/admin");

  const summary = page.getByRole("region", { name: "Enterprise summary" });
  await expect(summary).toContainText("3 in total");
  await expect(summary).toContainText("Active 3");
  await expect(summary).toContainText("Suspended 0");
  await expect(summary).toContainText("Never recorded 3");
  // The weekly count sits beside the summary in the same row, as a chart.
  const weekly = page.getByRole("region", { name: "New enterprises per week" });
  await expect(weekly).toBeVisible();
  const [summaryBox, weeklyBox] = await Promise.all([
    summary.boundingBox(),
    weekly.boundingBox(),
  ]);
  expect(Math.abs((summaryBox?.y ?? 0) - (weeklyBox?.y ?? 99))).toBeLessThan(2);

  await expect(page.getByRole("tab", { name: /^All/ })).toContainText("3");
  await expect(page.getByRole("tab", { name: /^Suspended/ })).toContainText(
    "0",
  );
  const names = await enterprisesTable(page)
    .getByRole("rowheader")
    .allInnerTexts();
  expect(names).toEqual(["Acme Research", "Birch Labs", "Cedar Works"]);
  await expect(page.getByText("1–3 of 3 enterprises")).toBeVisible();
});

test("search, the status tabs and the quick filters narrow the list and clearing restores it", async ({
  page,
  request,
}) => {
  await seedList(request);
  await signInAsAdmin(page);
  await page.goto("/admin");
  const table = enterprisesTable(page);

  await page.getByLabel("Search enterprises").fill("cedar-");
  await expect(table.getByRole("row")).toHaveCount(2);
  await expect(table.getByRole("row", { name: /Cedar Works/ })).toBeVisible();
  await expect(
    page.getByRole("status").filter({ hasText: "1 of 3 enterprises match" }),
  ).toBeVisible();

  await page.getByLabel("Search enterprises").fill("nobody");
  await expect(
    page.getByText("No enterprises match these filters"),
  ).toBeVisible();
  await page.getByRole("button", { name: "Clear filters" }).click();
  await expect(table.getByRole("row")).toHaveCount(4);

  await page.getByRole("tab", { name: /^Suspended/ }).click();
  await expect(
    page.getByText("No enterprises match these filters"),
  ).toBeVisible();
  await page.getByRole("tab", { name: /^All/ }).click();

  const neverRecorded = page.getByRole("button", { name: /^Never recorded/ });
  await neverRecorded.click();
  await expect(neverRecorded).toHaveAttribute("aria-pressed", "true");
  await expect(table.getByRole("row")).toHaveCount(4);
  await neverRecorded.click();
  await expect(neverRecorded).toHaveAttribute("aria-pressed", "false");
});

test("the cards view lists the same enterprises and each opens its page", async ({
  page,
  request,
}) => {
  await seedList(request);
  await signInAsAdmin(page);
  await page.goto("/admin");
  await page.getByRole("button", { name: "Cards" }).click();
  await expect(enterprisesTable(page)).toHaveCount(0);

  const cards = page.getByRole("list", { name: "Enterprise cards" });
  await expect(cards.getByRole("listitem")).toHaveCount(3);
  const birch = cards.getByRole("listitem").filter({ hasText: "Birch Labs" });
  await expect(birch).toContainText("birch-labs");
  await expect(birch).toContainText("Active");
  await expect(birch).toContainText("No run recorded");
  await birch.getByRole("link", { name: "Open enterprise Birch Labs" }).click();
  await expect(page).toHaveURL(/\/admin\/enterprises\/[0-9a-f-]{36}$/);
  await expect(
    page.getByRole("heading", { level: 1, name: "Birch Labs" }),
  ).toBeVisible();
});

test("New enterprise opens the step-by-step flow", async ({ page }) => {
  await signInAsAdmin(page);
  await page.goto("/admin");
  await page.getByRole("link", { name: "New enterprise" }).click();
  await expect(page).toHaveURL(/\/admin\/enterprises\/new$/);
  await expect(
    page.getByRole("heading", { level: 1, name: "New enterprise" }),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { level: 2, name: "Company" }),
  ).toBeVisible();
});

test("on a large screen the page does not scroll and the table takes the height that is left", async ({
  page,
  request,
}) => {
  await seedList(request);
  await page.setViewportSize({ width: 1440, height: 900 });
  await signInAsAdmin(page);
  await page.goto("/admin");
  const table = enterprisesTable(page);
  await expect(table).toBeVisible();
  const layout = await page.evaluate(() => {
    const main = document.querySelector("main");
    const pager = document.querySelector('nav[aria-label="enterprises pages"]');
    const region = document.querySelector(
      '[role="region"][aria-label^="Enterprises table"]',
    );
    return {
      pageScroll: document.documentElement.scrollHeight - window.innerHeight,
      mainScroll: (main?.scrollHeight ?? 0) - (main?.clientHeight ?? 0),
      // Three rows are about 150 px; the table must be taller, with the pager right under it.
      tableHeight: region?.getBoundingClientRect().height ?? 0,
      gapToPager:
        (pager?.getBoundingClientRect().top ?? 0) -
        (region?.getBoundingClientRect().bottom ?? 0),
    };
  });
  expect(layout.pageScroll).toBeLessThanOrEqual(0);
  expect(layout.mainScroll).toBeLessThanOrEqual(0);
  expect(layout.tableHeight).toBeGreaterThan(250);
  expect(layout.gapToPager).toBeLessThan(24);
});

test("at 390 pixels the cards stack and the page does not scroll sideways", async ({
  page,
  request,
}) => {
  await seedList(request);
  await page.setViewportSize({ width: 390, height: 844 });
  await signInAsAdmin(page);
  await page.goto("/admin");
  await page.getByRole("button", { name: "Cards" }).click();
  await expect(
    page.getByRole("list", { name: "Enterprise cards" }),
  ).toBeVisible();
  const overflow = await page.evaluate(
    () =>
      document.documentElement.scrollWidth -
      document.documentElement.clientWidth,
  );
  expect(overflow).toBeLessThanOrEqual(0);
});

test("the charts show new enterprises per week and when each last recorded, with the numbers as text", async ({
  page,
  request,
}) => {
  await seedList(request);
  await signInAsAdmin(page);
  await page.goto("/admin");

  const created = page.getByRole("region", {
    name: "New enterprises per week",
    exact: true,
  });
  await expect(created.getByRole("img").first()).toHaveAttribute(
    "data-chart-ready",
    "true",
  );
  // All three enterprises were created just now, so the newest week holds them.
  await expect(created).toContainText(/New enterprises per week, oldest first/);
  await expect(created).toContainText(/: 3\.$/);

  const recency = page.getByRole("region", {
    name: "When enterprises last recorded a run",
    exact: true,
  });
  await expect(recency.getByRole("img").first()).toHaveAttribute(
    "data-chart-ready",
    "true",
  );
  await expect(recency).toContainText("Never recorded: 3");
});
