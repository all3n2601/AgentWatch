import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { signInAsAdmin, signUpMember } from "./auth-helpers";
import { resetAuthFixture } from "./identity-control";
import {
  removeSdkManifest,
  restoreSdkFixture,
  SDK_E2E_API_ADDRESS,
  SDK_FIXTURE,
  SDK_FIXTURE_SHA256,
  tamperSdkFixture,
} from "./sdk-fixture";

// The member SDK download against the web server with web auth `required` and a tiny fake wheel
// in AGENTWATCH_SDK_DIR (e2e/sdk-fixture.ts). Layout and accessibility at 390, 768, 1280 and
// 200% zoom are in auth-layout.spec.ts.

const MEMBER_EMAIL = "member@acme.test";
/** Relative to apps/web, where Playwright runs. */
const EXAMPLE_FILE = path.resolve(
  process.cwd(),
  "../../packages/sdk-python/examples/record_run.py",
);
const sha256 = (bytes: Buffer) =>
  createHash("sha256").update(bytes).digest("hex");

test.beforeEach(async ({ request }) => {
  restoreSdkFixture();
  await resetAuthFixture(request);
});
// A spec that damages the directory must not leave it damaged for the next one.
test.afterEach(() => restoreSdkFixture());

const sdkTab = (page: Page) =>
  page.getByRole("tab", { name: "SDK", exact: true });

test("a member sees the package facts and downloads exactly the checked wheel", async ({
  page,
  request,
}, testInfo) => {
  await signUpMember(page, request, MEMBER_EMAIL);
  await page.goto("/settings");
  await sdkTab(page).click();
  await expect(page).toHaveURL(/\/settings\?view=sdk$/);

  const panel = page.getByRole("tabpanel", { name: "SDK", exact: true });
  await expect(panel).toContainText(SDK_FIXTURE.version);
  await expect(panel).toContainText(SDK_FIXTURE.requiresPython);
  await expect(panel).toContainText(SDK_FIXTURE.filename);
  // Read inside the tab panel: until React reveals a streamed section, a hidden copy of it can
  // sit at the end of the document, and a page-wide match would find both.
  const shown = (await panel.getByTestId("sdk-sha256").textContent()) ?? "";
  expect(shown).toBe(SDK_FIXTURE_SHA256);

  const download = page.waitForEvent("download");
  await page
    .getByRole("link", { name: `Download ${SDK_FIXTURE.filename}` })
    .click();
  const file = await download;
  expect(file.suggestedFilename()).toBe(SDK_FIXTURE.filename);
  const saved = testInfo.outputPath(file.suggestedFilename());
  await file.saveAs(saved);
  const bytes = readFileSync(saved);
  expect(bytes.equals(SDK_FIXTURE.bytes)).toBe(true);
  expect(sha256(bytes)).toBe(shown);
});

test("the install and first-run commands are copyable and use the manifest's file name", async ({
  page,
  request,
}) => {
  await signUpMember(page, request, MEMBER_EMAIL);
  await page.goto("/settings?view=sdk");
  await expect(
    page.getByText(`pip install ./${SDK_FIXTURE.filename}`, { exact: true }),
  ).toBeVisible();
  await expect(
    page.getByText(`uv pip install ./${SDK_FIXTURE.filename}`, {
      exact: true,
    }),
  ).toBeVisible();

  await page
    .getByRole("button", { name: "Copy the pip install command" })
    .click();
  await expect(
    page.getByRole("button", { name: "Copied the pip install command" }),
  ).toBeVisible();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(
    `pip install ./${SDK_FIXTURE.filename}`,
  );

  // The operator-set API address replaces the placeholder in the environment commands.
  await page
    .getByRole("button", { name: "Copy the environment variables" })
    .click();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(
    `export AGENTWATCH_API_URL=${SDK_E2E_API_ADDRESS}\nexport AGENTWATCH_API_KEY=aw_live_...`,
  );
  await expect(
    page.getByText("worker-address-from-your-administrator"),
  ).toHaveCount(0);

  // The checksum commands for each system name the manifest's file name.
  for (const command of [
    `sha256sum ${SDK_FIXTURE.filename}`,
    `shasum -a 256 ${SDK_FIXTURE.filename}`,
    `Get-FileHash -Algorithm SHA256 ${SDK_FIXTURE.filename}`,
  ])
    await expect(page.getByText(command, { exact: true })).toBeVisible();

  await page.getByRole("button", { name: "Copy the SHA-256" }).click();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(
    SDK_FIXTURE_SHA256,
  );

  await page
    .getByRole("button", { name: "Copy the example script record_run.py" })
    .click();
  const script = await page.evaluate(() => navigator.clipboard.readText());
  // The shown script is the example file that was run against a real worker.
  expect(script).toBe(readFileSync(EXAMPLE_FILE, "utf8"));

  // The link to the key manager opens the keys tab.
  await page.getByRole("link", { name: "SDK keys tab" }).click();
  await expect(page).toHaveURL(/\/settings\?view=keys$/);
  await expect(page.getByLabel("Key name")).toBeVisible();
});

test("a tampered wheel is refused by the route and the tab offers no download", async ({
  page,
  request,
}) => {
  await signUpMember(page, request, MEMBER_EMAIL);
  tamperSdkFixture();

  const response = await page.request.get("/api/sdk/wheel");
  expect(response.status()).toBe(503);
  expect(response.headers()["content-type"]).toContain("application/json");
  expect(response.headers()["cache-control"]).toBe("no-store");
  const body = (await response.json()) as { error: string; kind: string };
  expect(body.kind).toBe("integrity");
  expect(body.error).toContain("does not match");
  expect(response.headers()["x-content-sha256"]).toBeUndefined();

  await page.goto("/settings?view=sdk");
  await expect(
    page.getByRole("alert").filter({ hasText: "does not match its manifest" }),
  ).toBeVisible();
  await expect(page.getByRole("link", { name: /^Download / })).toHaveCount(0);
  await expect(page.getByTestId("sdk-sha256")).toHaveCount(0);
});

test("with no manifest the tab and route say the package was not built", async ({
  page,
  request,
}) => {
  await signUpMember(page, request, MEMBER_EMAIL);
  removeSdkManifest();

  const response = await page.request.get("/api/sdk/wheel");
  expect(response.status()).toBe(503);
  expect(((await response.json()) as { kind: string }).kind).toBe("not_built");

  await page.goto("/settings?view=sdk");
  await expect(
    page.getByText("The SDK package has not been built on this server."),
  ).toBeVisible();
  // A member is told who to ask, not the operator's build command.
  const notBuilt = page
    .getByRole("alert")
    .filter({ hasText: "has not been built" });
  await expect(notBuilt).toContainText("Ask your administrator.");
  await expect(notBuilt).not.toContainText("make sdk-wheel");
  await expect(page.getByRole("link", { name: /^Download / })).toHaveCount(0);
});

test("without a session the route answers 401 JSON, not a sign-in page", async ({
  request,
}) => {
  const response = await request.get("/api/sdk/wheel", { maxRedirects: 0 });
  expect(response.status()).toBe(401);
  expect(response.headers()["content-type"]).toContain("application/json");
  expect(await response.text()).not.toContain(SDK_FIXTURE.filename);
});

test("a query string cannot choose the file, and a platform admin may download too", async ({
  page,
}) => {
  await signInAsAdmin(page);
  const response = await page.request.get(
    "/api/sdk/wheel?filename=../../../etc/passwd&dir=/etc",
  );
  expect(response.status()).toBe(200);
  expect(response.headers()["content-disposition"]).toBe(
    `attachment; filename="${SDK_FIXTURE.filename}"`,
  );
  expect(response.headers()["x-content-sha256"]).toBe(SDK_FIXTURE_SHA256);
  expect(Buffer.from(await response.body()).equals(SDK_FIXTURE.bytes)).toBe(
    true,
  );
});
