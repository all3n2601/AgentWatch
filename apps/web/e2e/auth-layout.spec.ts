import { expect, test, type Page } from "@playwright/test";
import {
  pageOverflow,
  seriousA11yViolations,
  unscrollableOverflow,
} from "./audit";
import {
  mainNavigation,
  MEMBER_NAV,
  signInAsAdmin,
  signUpMember,
} from "./auth-helpers";
import { pathReport, slowRunReport } from "./fixtures/analysis";
import {
  registerHomeRun,
  resetAuthFixture,
  scriptAnalysis,
  SEEDED_ENTERPRISE,
  seedEnterprise,
  takeAuthLiveListDown,
} from "./identity-control";
import { restoreSdkFixture, tamperSdkFixture } from "./sdk-fixture";

// Layout and accessibility of the sign-in, member Settings and admin pages at 390, 768,
// 1280 and 200% zoom (the auth-layout-* projects in playwright.config.ts): no page-level
// horizontal scroll, wide content only inside labelled regions, and no serious or critical
// axe-core finding (WCAG 2.x A/AA). Synthetic fixture accounts only.

test.beforeEach(async ({ request }) => resetAuthFixture(request));

async function expectFits(page: Page, name: string) {
  const { scrollWidth, clientWidth } = await pageOverflow(page);
  expect(
    scrollWidth,
    `${name}: the page scrolls sideways (${scrollWidth} > ${clientWidth} px)`,
  ).toBeLessThanOrEqual(clientWidth);
  expect(await unscrollableOverflow(page), name).toEqual([]);
  expect(await seriousA11yViolations(page), name).toEqual([]);
}

for (const scheme of ["dark", "light"] as const)
  test(`the landing page fits and passes the accessibility scan in the ${scheme} theme`, async ({
    page,
  }) => {
    // The theme follows the system setting until a visitor picks one.
    await page.emulateMedia({ colorScheme: scheme });
    await page.goto("/");
    await expect(page.locator("html")).toHaveClass(
      scheme === "dark" ? /dark/ : /^((?!dark).)*$/,
    );
    await expect(
      page.getByRole("heading", { level: 1, name: /See where your agent/ }),
    ).toBeVisible();
    // The hero's call to action must be on the first screen, even at 200% zoom.
    await expect(
      page.getByRole("link", { name: "Sign in" }).first(),
    ).toBeInViewport();
    await expectFits(page, `landing (${scheme})`);
    // The same page far down: the scroll-driven sections are in their end state.
    await page
      .getByRole("heading", { name: /Record a first run/ })
      .scrollIntoViewIfNeeded();
    await expectFits(page, `landing, scrolled to the end (${scheme})`);
  });

test("sign-in pages fit and pass the accessibility scan", async ({ page }) => {
  await page.goto("/login");
  // At 200% zoom the form may sit below the fold; it must be one scroll away, not cut off.
  const signIn = page.getByRole("button", { name: "Sign in", exact: true });
  await signIn.scrollIntoViewIfNeeded();
  await expect(signIn).toBeInViewport();
  await expectFits(page, "login");

  // The error state is the longest text the page shows.
  await page
    .getByLabel("Email")
    .fill("someone-with-a-long-address@a-long-enterprise-name.test");
  await page.locator("#password").fill("wrong-password-TEST");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(
    page.getByText("The email or password is incorrect."),
  ).toBeVisible();
  await expectFits(page, "login with error");

  await page.goto("/login?reason=suspended");
  await expectFits(page, "login suspended notice");
  await page.goto("/accept-invite?token=aw_invite_TEST_0001");
  await expectFits(page, "accept invite");
  await page.goto("/accept-invite");
  await expectFits(page, "incomplete invite");
});

test("member Settings fits, with the one-time key notice open", async ({
  page,
  request,
}) => {
  await signUpMember(
    page,
    request,
    "member-with-a-long-address@acme-research.test",
  );
  const navigation = mainNavigation(page);
  for (const name of MEMBER_NAV)
    await expect(
      navigation.getByRole("link", { name, exact: true }),
    ).toBeAttached();

  await page.goto("/settings");
  await expect(
    page.getByRole("heading", { level: 1, name: /settings/i }),
  ).toBeVisible();
  await expectFits(page, "settings account");

  await page.goto("/settings?view=keys");
  await expect(page.getByLabel("Key name")).toBeVisible();
  await expectFits(page, "settings keys empty");

  await page
    .getByLabel("Key name")
    .fill("a-long-descriptive-service-name-for-the-ci-pipeline");
  await page.getByRole("button", { name: "Create key" }).click();
  await expect(page.getByTestId("new-key-token")).toBeVisible();
  await expectFits(page, "settings keys with the new key notice");

  await page.getByRole("button", { name: "I have saved the key" }).click();
  await page.getByRole("button", { name: /^Revoke key / }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await expectFits(page, "settings revoke sheet");
});

test("member SDK tab fits, ready and with a damaged package", async ({
  page,
  request,
}) => {
  restoreSdkFixture();
  try {
    await signUpMember(
      page,
      request,
      "member-with-a-long-address@acme-research.test",
    );
    await page.goto("/settings?view=sdk");
    await expect(page.getByTestId("sdk-sha256")).toBeVisible();
    await expectFits(page, "settings sdk ready");

    // The longest unavailable text, and the tab without its download.
    tamperSdkFixture();
    await page.goto("/settings?view=sdk");
    await expect(
      page.getByText("does not match its manifest", { exact: false }),
    ).toBeVisible();
    await expectFits(page, "settings sdk integrity failure");
  } finally {
    restoreSdkFixture();
  }
});

test("admin pages fit, with the invite link notice open", async ({ page }) => {
  await signInAsAdmin(page);
  await expect(
    page.getByRole("heading", { level: 1, name: "Enterprises" }),
  ).toBeVisible();
  await expectFits(page, "admin enterprises");

  await page.goto(`/admin/enterprises/${SEEDED_ENTERPRISE.enterpriseId}`);
  await expect(
    page.getByRole("heading", { level: 1, name: SEEDED_ENTERPRISE.name }),
  ).toBeVisible();
  await expectFits(page, "admin enterprise");

  await page
    .getByLabel("Invitee's email")
    .fill("a-new-member-with-a-long-address@acme-research.test");
  await page.getByRole("button", { name: "Create invite" }).click();
  await expect(page.getByTestId("revealed-link")).toBeVisible();
  await expectFits(page, "admin enterprise with the invite link notice");

  await page.goto("/admin/audit");
  await expect(
    page.getByRole("heading", { level: 1, name: "Audit log" }),
  ).toBeVisible();
  await expectFits(page, "admin audit");

  // The scripted worker of these tests has no policy API, so Controls reads as unavailable.
  await page.goto("/controls");
  await expect(
    page.getByRole("heading", { level: 1, name: "Controls" }),
  ).toBeVisible();
  await expect(page.getByText("Policy could not be read")).toBeVisible();
  await expectFits(page, "admin controls, policy unavailable");
});

test("the admin analyses fit and pass the accessibility scan in every tab", async ({
  page,
}) => {
  await signInAsAdmin(page);
  await page.goto("/admin/overview");
  await expect(
    page.getByRole("heading", { level: 1, name: "Overview", exact: true }),
  ).toBeVisible();
  await expectFits(page, "admin overview");
  for (const [path, heading] of [
    ["/admin/users", "Users"],
    ["/admin/keys", "SDK keys"],
    ["/admin/enterprises/new", "New enterprise"],
  ] as const) {
    await page.goto(path);
    await expect(
      page.getByRole("heading", { level: 1, name: heading }),
    ).toBeVisible();
    await expectFits(page, `admin ${heading}`);
  }
  const views = [
    ["/admin/health", ["status", "journey", "activity", "rules"]],
    ["/admin/load", ["time", "senders", "storage"]],
  ] as const;
  for (const [path, tabs] of views)
    for (const tab of tabs) {
      await page.goto(`${path}?view=${tab}`);
      await expect(
        page.locator('[data-slot="analysis-answer"]').first(),
      ).toBeVisible();
      await expectFits(page, `${path} ${tab}`);
    }
});

/**
 * Every link and button in the page's main landmark is at least 44 CSS pixels tall. A control
 * that is drawn smaller (the 3D campus's stage chips) counts when its `::after` hit area is
 * absolutely positioned and at least 44 pixels tall. That reads only the pseudo-element's
 * computed height and position: a hit area that an ancestor clips (as `overflow-x-clip` clips
 * the "Agent gateway" chip at 390 px) would still pass, so this is not a visibility check.
 */
async function expectTargetsAtLeast44(page: Page, name: string) {
  const small = await page.locator("main").evaluate((main) =>
    [...main.querySelectorAll<HTMLElement>("a[href], button")]
      .filter((element) => element.getClientRects().length > 0)
      .map((element) => {
        const hit = getComputedStyle(element, "::after");
        const hitArea =
          hit.position === "absolute" ? parseFloat(hit.height) : 0;
        return {
          label: (element.textContent ?? "").trim().slice(0, 40),
          height: Math.max(element.getBoundingClientRect().height, hitArea),
        };
      })
      .filter(({ height }) => height < 43.5),
  );
  expect(small, `${name}: targets under 44 px`).toEqual([]);
}

/**
 * No text of the page title block overlaps a stage chip of the campus: in the one-screen layout
 * the block floats over the scene, so a long title would otherwise run under the chips.
 */
async function expectHeaderClearOfStageChips(page: Page, name: string) {
  const overlaps = await page.evaluate(() => {
    const block = document.querySelector("main h1")?.parentElement;
    const legend = document.querySelector(
      'ul[aria-label="Traffic legend"]',
    )?.parentElement;
    if (!block || !legend) return ["no title block or legend"];
    // The live Home's scope lines under the title are part of the title block.
    const scopeLines = document.querySelector(
      '[data-testid="live-home-scope"]',
    );
    const boxes = [
      ...block.children,
      ...legend.children,
      ...(scopeLines ? scopeLines.children : []),
    ].map((child) => child.getBoundingClientRect());
    return [
      ...document.querySelectorAll<HTMLElement>(
        'ul[aria-label="Pipeline stages"] button',
      ),
    ]
      .filter((chip) => {
        const chipBox = chip.getBoundingClientRect();
        return boxes.some(
          (box) =>
            box.width > 0 &&
            box.left < chipBox.right &&
            box.right > chipBox.left &&
            box.top < chipBox.bottom &&
            box.bottom > chipBox.top,
        );
      })
      .map((chip) => chip.getAttribute("aria-label") ?? "");
  });
  expect(
    overlaps,
    `${name}: the title block or legend runs under stage chips`,
  ).toEqual([]);
}

/**
 * Shows the campus with its traffic paused, for a Home audit. Animated traffic renders frames
 * continuously; under software WebGL (CI has no GPU) that starves the page's main thread, so
 * sign-up, loading, clicks and every page evaluation slowed and single Home states overran the
 * 30 s test timeout at 200% zoom. So the Home tests load with reduced motion, which draws the
 * scene only on demand and leaves the pause control out, then turn motion back on and pause at
 * once, so the control is in the layout the audits check (labelled "Play traffic"). The pause
 * is a dispatched click: a pointer click waits for the animated frames and took 11 s at 200% zoom
 * in a 4-CPU Linux container. Without WebGL the page shows the static picture and no control.
 */
async function showPausedCampus(page: Page) {
  const webgl = await page.evaluate(() =>
    Boolean(document.createElement("canvas").getContext("webgl2")),
  );
  if (!webgl) return;
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page
    .getByRole("button", { name: "Pause traffic" })
    .dispatchEvent("click");
  await expect(
    page.getByRole("button", { name: "Play traffic" }),
  ).toHaveAttribute("aria-pressed", "true");
}

// Each Home state is its own test, and each loads with reduced motion and audits the campus
// paused (see showPausedCampus): five audited loads in one test overran the 30 s test timeout on
// CI.
test.describe("the enterprise Home fits and passes the accessibility scan", () => {
  test.use({ reducedMotion: "reduce" });
  const longLabel =
    "Mödel 模型 with spaces — a deliberately very long label that must wrap at every width";
  const unbrokenLabel = "ünbröken".repeat(16);

  test.beforeEach(async ({ page, request }) => {
    for (const [model, sequence] of [
      ["qwen3:1.7b", 1],
      ["qwen3:1.7b", 2],
      ["llama3:8b", 3],
      ["none", 4],
      [longLabel, 5],
      [null, 6],
      // The longest label the SDK accepts (128 characters), with nowhere to break.
      [unbrokenLabel, 7],
    ] as const)
      await registerHomeRun(request, SEEDED_ENTERPRISE.enterpriseId, {
        model,
        sequence,
        state: sequence === 2 ? "failed" : "completed",
        steps: [
          { type: "tool", queueSeconds: 1, executionSeconds: 2 },
          { type: "model_call", queueSeconds: 0.25, executionSeconds: 3 },
        ],
        // A truncated attribution page on one run gives the page its coverage notes.
        attributionRows: sequence === 1 ? 257 : sequence === 2 ? 3 : undefined,
      });
    await signUpMember(
      page,
      request,
      "member-with-a-long-address@acme-research.test",
    );
  });

  test("with coverage notes", async ({ page }) => {
    await page.goto("/");
    await expect(
      page.getByRole("heading", { level: 1, name: "Home" }),
    ).toBeVisible();
    await expect(page.getByTestId("live-home-scope")).toBeVisible();
    // The 3D campus (or its static picture) is part of every layout checked here.
    await expect(
      page.getByRole("list", { name: "Pipeline stages" }),
    ).toBeVisible();
    await expect(
      page.getByText(/excess wait not measured for live runs/),
    ).toBeVisible();
    await expect(
      page.getByRole("region", { name: "Coverage notes" }),
    ).toBeVisible();
    await showPausedCampus(page);
    await expectFits(page, "home with coverage notes");
    await expectHeaderClearOfStageChips(page, "home");
    await expectTargetsAtLeast44(page, "home");
  });

  // The unlabelled group and the long labels are the switcher's widest links.
  test("with no model recorded", async ({ page }) => {
    await page.goto("/?unlabelled=1");
    await expect(page.getByTestId("live-home-scope")).toContainText(
      "no model recorded",
    );
    await showPausedCampus(page);
    await expectFits(page, "home, no model recorded");
  });

  test("with a long model label", async ({ page }) => {
    await page.goto(`/?model=${encodeURIComponent(longLabel)}`);
    await expect(page.getByTestId("live-home-scope")).toContainText(
      "deliberately",
    );
    await showPausedCampus(page);
    await expectFits(page, "home, long model label");
    await expectHeaderClearOfStageChips(page, "home, long model label");
    await expectTargetsAtLeast44(page, "home, long model label");
  });

  test("with an unbroken 128-character model label", async ({ page }) => {
    await page.goto(`/?model=${encodeURIComponent(unbrokenLabel)}`);
    await expect(page.getByTestId("live-home-scope")).toContainText("ünbröken");
    await showPausedCampus(page);
    await expectFits(page, "home, unbroken 128-character label");
    await expectHeaderClearOfStageChips(
      page,
      "home, unbroken 128-character label",
    );
  });

  test("when the worker cannot list runs", async ({ page, request }) => {
    await takeAuthLiveListDown(request);
    await page.goto("/");
    await expect(
      page.getByText("Your recorded runs could not be read"),
    ).toBeVisible();
    await expectFits(page, "home unavailable");
  });
});

test("the empty enterprise Home and an admin's scoped Home fit", async ({
  page,
  request,
}) => {
  // Loaded with reduced motion and audited paused, as the Home tests above (showPausedCampus).
  await page.emulateMedia({ reducedMotion: "reduce" });
  const other = await seedEnterprise(request, "Globex Labs", "globex-labs");
  await registerHomeRun(request, other, {
    model: "globex-model",
    sequence: 1,
    steps: [{ type: "tool" }],
  });
  await signUpMember(page, request, "member-with-a-long-address@acme.test");
  await page.goto("/");
  await expect(page.getByText("No runs recorded yet")).toBeVisible();
  await expectFits(page, "home empty");
  await expectTargetsAtLeast44(page, "home empty");

  await page.context().clearCookies();
  await signInAsAdmin(page);
  await page.goto(`/?enterprise=${other}`);
  await expect(page.getByTestId("live-home-scope")).toBeVisible();
  await showPausedCampus(page);
  await expectFits(page, "admin scoped home");
  await expectTargetsAtLeast44(page, "admin scoped home");
});

test("the Analysis page fits with both analyses, empty and unreadable", async ({
  page,
  request,
}) => {
  const acme = SEEDED_ENTERPRISE.enterpriseId;
  await scriptAnalysis(request, {
    kind: "slow-runs",
    scope: acme,
    body: slowRunReport(),
  });
  for (const task of [null, "fix-window-count"])
    await scriptAnalysis(request, {
      kind: "paths",
      scope: acme,
      task,
      body: pathReport(),
    });
  await signUpMember(page, request, "member-with-a-long-address@acme.test");
  await page.goto("/analysis");
  await expect(page.getByTestId("run-paths-lead")).toBeVisible();
  await expect(page.getByTestId("slow-runs-lead")).toBeVisible();
  // The navigation offers Analysis at every width, the mobile grid included.
  await expect(
    mainNavigation(page).getByRole("link", { name: "Analysis", exact: true }),
  ).toBeVisible();
  await expectFits(page, "analysis");
  await expectTargetsAtLeast44(page, "analysis");

  await page.context().clearCookies();
  await signInAsAdmin(page);
  await page.goto("/analysis?enterprise=unassigned");
  await expect(page.getByText("Nothing to compare yet").first()).toBeVisible();
  await expectFits(page, "analysis empty");

  await scriptAnalysis(request, {
    kind: "slow-runs",
    scope: "unassigned",
    status: 503,
    body: { detail: "Database unavailable" },
  });
  await page.reload();
  await expect(
    page.getByText("Unusually slow runs could not be read"),
  ).toBeVisible();
  await expectFits(page, "analysis unavailable");
});
