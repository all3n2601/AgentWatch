import { defineConfig, devices } from "@playwright/test";
import { AUDIT_VIEWPORTS } from "./e2e/viewports";
import {
  AUTH_FIXTURE_API_PORT,
  AUTH_WEB_PORT,
  FIXTURE_API_PORT,
  WEB_PORT,
} from "./e2e/fixture-control";
import { E2E_DATA_DIR } from "./e2e/local-data";
import {
  restoreSdkFixture,
  SDK_E2E_API_ADDRESS,
  SDK_FIXTURE_DIR,
} from "./e2e/sdk-fixture";

// Browser tests of the live view against a scripted live API (e2e/fixture-api.ts). They run
// the production build, so run `pnpm build` first; CI builds before this step. The sign-in and
// admin specs use the "auth-" projects and their own pair of servers.

/** Layout and accessibility specs run at every audit viewport; the rest at desktop only. */
const VIEWPORT_SPECS = /(responsive|a11y)\.spec\.ts$/;

/**
 * Sign-in and admin specs. They need web auth `required`, so they run against their own fixture
 * API and web server (below) and the specs above, which run with web auth off, ignore them.
 */
const AUTH_SPECS =
  /\/(auth|admin|admin-analysis|admin-overview|admin-enterprises|admin-enterprise-controls|member-assistant|admin-onboarding|admin-users|admin-keys|sdk|home-live|analysis|landing)\.spec\.ts$/;
/** Layout and accessibility of the sign-in, member and admin pages, at the audit viewports. */
const AUTH_LAYOUT_SPECS = /\/auth-layout\.spec\.ts$/;
/** The viewports the brief asks of the sign-in pages: 390, 768, 1280 and 200% zoom. */
const AUTH_LAYOUT_VIEWPORTS = new Set([
  "mobile-390",
  "tablet-768",
  "desktop-1280x800",
  "zoom-200",
]);

// The auth web server serves a tiny fake wheel from here (e2e/sdk-fixture.ts); written before
// the servers start, and rewritten by the specs that damage it.
restoreSdkFixture();

const fixtureApiUrl = `http://127.0.0.1:${FIXTURE_API_PORT}`;
const webUrl = `http://127.0.0.1:${WEB_PORT}`;
const authFixtureApiUrl = `http://127.0.0.1:${AUTH_FIXTURE_API_PORT}`;
const authWebUrl = `http://127.0.0.1:${AUTH_WEB_PORT}`;

export default defineConfig({
  testDir: "./e2e",
  testMatch: "**/*.spec.ts",
  // The tests share one fixture API, whose run list is global, so they run one at a time.
  fullyParallel: false,
  workers: 1,
  // A failure is reported, never retried into a pass.
  retries: 0,
  // How long an assertion waits for the page to reach the expected state. A client-side
  // navigation commits its address only when the next page's server render arrives, and on
  // the CI runner that render of a workspace page can take several seconds: the same specs
  // run 3 to 13 times slower there than on a developer laptop, and `toHaveURL` after a link
  // or model choice failed at Playwright's default of 5 s with the old address still shown.
  // The assertions are unchanged; only the wait for them is longer.
  expect: { timeout: 15_000 },
  forbidOnly: !!process.env.CI,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  // Reduced motion keeps entrance animations out of the screenshots, accessibility scans and
  // geometry checks, so a page is the same whenever the test looks at it.
  use: {
    baseURL: webUrl,
    trace: "retain-on-failure",
    reducedMotion: "reduce",
  },
  projects: [
    {
      name: "chromium",
      testIgnore: [VIEWPORT_SPECS, AUTH_SPECS, AUTH_LAYOUT_SPECS],
      use: { ...devices["Desktop Chrome"] },
    },
    ...AUDIT_VIEWPORTS.map(({ name, viewport, mobile, deviceScaleFactor }) => ({
      name,
      testMatch: VIEWPORT_SPECS,
      use: {
        ...devices["Desktop Chrome"],
        viewport,
        deviceScaleFactor: deviceScaleFactor ?? 1,
        isMobile: mobile,
        hasTouch: mobile,
      },
    })),
    {
      name: "auth-chromium",
      testMatch: AUTH_SPECS,
      use: {
        ...devices["Desktop Chrome"],
        baseURL: authWebUrl,
        // The invite and key notices copy to the clipboard; the specs read it back.
        permissions: ["clipboard-read", "clipboard-write"],
      },
    },
    ...AUDIT_VIEWPORTS.filter(({ name }) =>
      AUTH_LAYOUT_VIEWPORTS.has(name),
    ).map(({ name, viewport, mobile, deviceScaleFactor }) => ({
      name: `auth-layout-${name}`,
      testMatch: AUTH_LAYOUT_SPECS,
      use: {
        ...devices["Desktop Chrome"],
        baseURL: authWebUrl,
        viewport,
        deviceScaleFactor: deviceScaleFactor ?? 1,
        isMobile: mobile,
        hasTouch: mobile,
      },
    })),
  ],
  webServer: [
    {
      command: "node --import tsx e2e/fixture-api.ts",
      url: `${fixtureApiUrl}/v1/live/runs`,
      reuseExistingServer: false,
    },
    {
      command: `pnpm exec next start --port ${WEB_PORT} --hostname 127.0.0.1`,
      url: `${webUrl}/api/live/runs`,
      reuseExistingServer: false,
      env: {
        AGENTWATCH_API_URL: fixtureApiUrl,
        // These specs test the workspace, not sign-in (the auth-* projects do), so this
        // production server runs with web auth off against the scripted fixture API.
        AGENTWATCH_WEB_AUTH: "off",
        // No local artifacts or GPU probes: the page must show only fixture API data.
        AGENTWATCH_DATA_DIR: E2E_DATA_DIR,
      },
    },
    {
      // A second instance of the same fixture API on its own port, for the auth specs.
      command: "node --import tsx e2e/fixture-api.ts",
      url: `${authFixtureApiUrl}/v1/live/runs`,
      reuseExistingServer: false,
      env: { FIXTURE_API_PORT: String(AUTH_FIXTURE_API_PORT) },
    },
    {
      command: `pnpm exec next start --port ${AUTH_WEB_PORT} --hostname 127.0.0.1`,
      url: `${authWebUrl}/login`,
      reuseExistingServer: false,
      env: {
        AGENTWATCH_API_URL: authFixtureApiUrl,
        AGENTWATCH_WEB_AUTH: "required",
        // Invite links are built from this, never from the request's Host header.
        AGENTWATCH_WEB_PUBLIC_URL: authWebUrl,
        // The service token is ignored in required mode; blank it so a developer's shell
        // value cannot reach this server.
        AGENTWATCH_SERVICE_TOKEN: "",
        // The specs change the scripted runs and reload within seconds, so the Home's short
        // reuse of a load (default 5 s) is off here; its unit tests cover the reuse itself.
        AGENTWATCH_HOME_COOLDOWN_SECONDS: "0",
        AGENTWATCH_DATA_DIR: E2E_DATA_DIR,
        AGENTWATCH_SDK_DIR: SDK_FIXTURE_DIR,
        // The address the SDK tab puts in the first-run commands (specs read it back).
        AGENTWATCH_SDK_API_URL: SDK_E2E_API_ADDRESS,
      },
    },
  ],
});
