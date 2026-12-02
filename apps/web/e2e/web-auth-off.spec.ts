import { expect, test } from "@playwright/test";

// Web auth `off` (the mode of these servers, as with `make dev-web`) has no account: the
// worker's admin routes cannot be called, so the admin surface is hidden rather than left to
// fail on every request.

test("the Admin link and the enterprise selector are not offered", async ({
  page,
}) => {
  await page.goto("/runs");
  const navigation = page.getByRole("navigation", { name: "Main navigation" });
  await expect(navigation.getByRole("link", { name: "Runs" })).toBeVisible();
  await expect(navigation.getByRole("link", { name: "Admin" })).toHaveCount(0);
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
