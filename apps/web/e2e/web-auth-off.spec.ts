import { expect, test } from "@playwright/test";
import { registerRun, resetFixtureApi } from "./fixture-control";
import { fixtureRun, newRunId, snapshot, stepEvent } from "./live-runs";

// Web auth `off` (the mode of these servers, as with `make dev-web`) has no account: the
// worker's admin routes cannot be called, so the admin surface is hidden rather than left to
// fail on every request.

test("the admin pages and the enterprise selector are not offered", async ({
  page,
}) => {
  await page.goto("/runs");
  const navigation = page.getByRole("navigation", { name: "Main navigation" });
  await expect(navigation.getByRole("link", { name: "Runs" })).toBeVisible();
  await expect(
    navigation.getByRole("link", { name: "Enterprises" }),
  ).toHaveCount(0);
  await expect(navigation.getByRole("link", { name: "Users" })).toHaveCount(0);
  await expect(page.getByLabel("Enterprise")).toHaveCount(0);
  await expect(page.getByText("Enterprise list unavailable")).toHaveCount(0);
});

test("the admin pages answer 404", async ({ page }) => {
  for (const path of ["/admin", "/admin/audit"]) {
    const response = await page.goto(path);
    expect(response?.status(), path).toBe(404);
  }
});

test("Settings explains that the admin pages need a sign-in", async ({
  page,
}) => {
  await page.goto("/settings");
  await expect(page.getByRole("link", { name: "Open Admin" })).toHaveCount(0);
  await expect(
    page.getByText("Admin pages need a platform-admin sign-in."),
  ).toBeVisible();
});

test.describe("Home with a scope", () => {
  // These tests check figures and navigation, not the campus animation (the 3D campus tests do).
  // Animated traffic under software WebGL (CI has no GPU) starves the page's main thread, so
  // link clicks and streamed sections were slow enough to time out; with reduced motion the
  // scene is drawn only on demand.
  test.use({ reducedMotion: "reduce" });
  const SCOPE = "00000000-0000-4000-8000-000200000001";

  test.beforeEach(async ({ request }) => {
    await resetFixtureApi(request);
    const runId = newRunId();
    await registerRun(
      request,
      fixtureRun(
        runId,
        [
          snapshot(runId, {
            state: "completed",
            steps: [
              stepEvent("step-0", 2, "completed", {
                runId,
                submitted: 0,
                started: 1,
                finished: 3,
              }),
            ],
          }),
        ],
        { state: "completed", model: "off-mode-model" },
      ),
    );
  });
  test.afterEach(async ({ request }) => resetFixtureApi(request));

  test("an admin's ?enterprise= opens the live Home, named by its id because no enterprise list is readable", async ({
    page,
  }) => {
    await page.goto(`/?enterprise=${SCOPE}`);
    await expect(
      page.getByRole("heading", { level: 1, name: "Home" }),
    ).toBeVisible();
    // The loading state names the scope too; until React reveals the streamed page its copy is
    // in the DOM (hidden), so wait for the loaded scope lines first.
    await expect(page.getByTestId("live-home-scope")).toBeVisible();
    await expect(
      page.getByText(`Enterprise ${SCOPE}`, { exact: true }),
    ).toBeVisible();
    await expect(page.getByTestId("live-home-scope")).toContainText(
      "the newest run of off-mode-model",
    );
    // The scripted API sends no scope filter without a credential, so this shows only that the
    // page asked for and rendered a scope; tenancy itself is the worker's (required-mode specs).
    await expect(page.getByLabel("Enterprise")).toHaveCount(0);
  });

  test("the unassigned scope and an unscoped Home", async ({ page }) => {
    await page.goto("/?enterprise=unassigned");
    await expect(page.getByTestId("live-home-scope")).toBeVisible();
    await expect(
      page.getByText(
        "Unassigned runs, recorded before accounts or by the platform",
      ),
    ).toBeVisible();
    // No scope or an unusable one: the dataset Home, not the live Home.
    for (const path of ["/", "/?enterprise=garbage"]) {
      await page.goto(path);
      await expect(page.getByTestId("live-home-scope"), path).toHaveCount(0);
    }
  });
});
