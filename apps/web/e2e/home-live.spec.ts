import { expect, test, type Page } from "@playwright/test";
import { mainNavigation, signInAsAdmin, signUpMember } from "./auth-helpers";
import {
  registerHomeRun,
  resetAuthFixture,
  SEEDED_ENTERPRISE,
  seedEnterprise,
  takeAuthLiveCountsDown,
  takeAuthLiveListDown,
} from "./identity-control";

// The enterprise Home (a member's own recorded runs grouped by model; an admin's chosen scope)
// against the scripted worker with web auth `required`. Runs are synthetic test data. Each test
// starts from one admin and one enterprise.

const MEMBER_EMAIL = "member@acme.test";
const ACME = SEEDED_ENTERPRISE.enterpriseId;
const QWEN = "qwen3:1.7b";
const LLAMA = "llama3:8b";
/** A label that names the other enterprise's model, so any leak is a visible string. */
const FOREIGN_MODEL = "globex-secret-model";

test.beforeEach(async ({ request }) => resetAuthFixture(request));

// Every Home here loads with reduced motion: the tests check figures, navigation and the scene's
// chips and cards, not the animation. Animated traffic under software WebGL (CI has no GPU)
// starves the page's main thread, so link clicks and streamed sections were slow enough to time
// out. With reduced motion the scene is still drawn, only on demand; auth-layout.spec.ts turns
// motion on and pauses it.
test.use({ reducedMotion: "reduce" });

/**
 * Acme: two runs of one model (one failed), one of another and one with no model; Globex: two
 * runs of a model Acme never used. Returns Globex's id and run ids.
 */
async function seedTwoEnterprises(
  request: Parameters<typeof registerHomeRun>[0],
) {
  const globex = await seedEnterprise(request, "Globex Labs", "globex-labs");
  await registerHomeRun(request, ACME, {
    model: QWEN,
    sequence: 1,
    steps: [
      { type: "tool", queueSeconds: 1, executionSeconds: 2 },
      { type: "tool", queueSeconds: 1, executionSeconds: 2 },
    ],
  });
  await registerHomeRun(request, ACME, {
    model: QWEN,
    sequence: 2,
    state: "failed",
    steps: [{ type: "model_call", queueSeconds: 0.5, executionSeconds: 4 }],
  });
  await registerHomeRun(request, ACME, {
    model: LLAMA,
    sequence: 3,
    steps: [{ type: "retrieval", queueSeconds: 3, executionSeconds: 6 }],
  });
  await registerHomeRun(request, ACME, {
    model: null,
    sequence: 4,
    steps: [{ type: "tool", queueSeconds: 0, executionSeconds: 1 }],
  });
  const foreign = [
    await registerHomeRun(request, globex, {
      model: FOREIGN_MODEL,
      sequence: 5,
      steps: [{ type: "tool" }],
    }),
    await registerHomeRun(request, globex, {
      model: FOREIGN_MODEL,
      sequence: 6,
      steps: [{ type: "tool" }],
    }),
  ];
  return { globex, foreign };
}

const modelSelect = (page: Page) =>
  page.getByRole("combobox", { name: "Model" });
/** Opens the model dropdown and chooses the group whose option text matches. */
async function chooseModel(page: Page, name: RegExp) {
  await modelSelect(page).click();
  await page.getByRole("option", { name }).click();
}
const scopeLine = (page: Page) => page.getByTestId("live-home-scope");
/** One row of the scope lines under the title: "Run figures", "All time" or "Step figures". */
const scopeRow = (page: Page, term: string) =>
  scopeLine(page)
    .locator("dt", { hasText: term })
    .locator("xpath=following-sibling::dd[1]");
const runStates = (page: Page) =>
  page.getByRole("figure", { name: "Run states" });
/** Every fixture run is registered within one minute of this time (tests/live-fixtures.ts). */
const WINDOW = "Oct 24, 2026, 12:00 UTC";
const homeHeading = (page: Page) =>
  page.getByRole("heading", { level: 1, name: "Home" });

test.describe("a member's Home", () => {
  test("groups only their enterprise's runs by model, with the unlabelled group first-class", async ({
    page,
    request,
  }) => {
    const { foreign } = await seedTwoEnterprises(request);
    await signUpMember(page, request, MEMBER_EMAIL);
    await page.goto("/");
    await expect(homeHeading(page)).toBeVisible();

    // Labels are shown exactly as the SDK recorded them, never prettified.
    await expect(modelSelect(page)).toHaveText("qwen3:1.7b · 2 runs");
    await modelSelect(page).click();
    await expect(page.getByRole("option")).toHaveText([
      "qwen3:1.7b · 2 runs",
      // Equal run counts: the group with the newest run first.
      "No model recorded · 1 run",
      "llama3:8b · 1 run",
    ]);
    await page.keyboard.press("Escape");
    // Under the title: the listed window with its dates, the worker's all-time count of the
    // enterprise's runs only, and the runs the step figures come from.
    await expect(
      page.getByText("Acme Research", { exact: true }),
    ).toBeVisible();
    await expect(scopeRow(page, "Run figures")).toHaveText(
      `All 4 runs · ${WINDOW}`,
    );
    await expect(scopeRow(page, "All time")).toHaveText(
      "4 runs · 3 completed · 1 failed · 0 cancelled · Oct 24, 2026",
    );
    await expect(scopeRow(page, "Step figures")).toHaveText(
      "the newest 2 runs of qwen3:1.7b",
    );
    // Run states of the selected model keep failed apart from completed, beside their window.
    await expect(runStates(page)).toHaveText(
      /Completed\s*1\s*Failed\s*1\s*Cancelled\s*0/,
    );
    await expect(page.getByTestId("live-run-states-window")).toHaveText(
      `2 of all 4 runs · ${WINDOW}`,
    );
    // Run states appear once, not again as a callout.
    await expect(
      page.getByRole("heading", { name: /^Run states/ }),
    ).toHaveCount(1);
    await expect(page.getByText("3 steps across 2 runs")).toBeVisible();
    await expect(
      page.getByText(/Summed over the finished steps/),
    ).toBeVisible();

    // Nothing of the other enterprise reaches the page.
    const text = await page.locator("body").innerText();
    const html = await page.content();
    expect(text).not.toContain(FOREIGN_MODEL);
    expect(text).not.toContain("Globex");
    for (const runId of foreign) expect(html).not.toContain(runId);
    // The dataset's release wording and assistant never appear on the live Home.
    expect(text).not.toMatch(/release|Recorded in .*not live traffic/i);
  });

  test("switching models changes the figures and the scope line", async ({
    page,
    request,
  }) => {
    await seedTwoEnterprises(request);
    await signUpMember(page, request, MEMBER_EMAIL);
    await page.goto("/");
    await expect(page.getByText("3 steps across 2 runs")).toBeVisible();

    await chooseModel(page, /llama3:8b/);
    await expect(page).toHaveURL(/\/\?model=llama3%3A8b$/);
    await expect(scopeRow(page, "Step figures")).toHaveText(
      "the newest run of llama3:8b",
    );
    // The window and all-time lines are the scope's, whichever model is selected.
    await expect(scopeRow(page, "Run figures")).toHaveText(
      `All 4 runs · ${WINDOW}`,
    );
    await expect(page.getByText("1 step across 1 run")).toBeVisible();
    await expect(runStates(page)).toHaveText(/Completed\s*1\s*Failed\s*0/);
    await expect(modelSelect(page)).toHaveText("llama3:8b · 1 run");

    await chooseModel(page, /No model recorded/);
    await expect(page).toHaveURL(/\/\?unlabelled=1$/);
    await expect(scopeRow(page, "Step figures")).toHaveText(
      "the newest run with no model recorded",
    );
  });

  test("a figure the runs cannot supply is labelled unavailable, never zero or filled in", async ({
    page,
    request,
  }) => {
    await seedTwoEnterprises(request);
    await signUpMember(page, request, MEMBER_EMAIL);
    await page.goto("/");
    await expect(homeHeading(page)).toBeVisible();
    // A figure under a heading carries its reason as muted text.
    const unavailable = (name: RegExp) =>
      page
        .getByText(name)
        .first()
        .locator("xpath=ancestor::div[contains(., 'Unavailable — ')][1]");
    // The learned model's reading is unavailable for the same reason, in its own section: a
    // failed read is never listed as a figure live runs do not measure.
    for (const label of [
      /^Host telemetry/,
      /^Rule baseline/,
      /^Learned model$/,
    ]) {
      await expect(unavailable(label), String(label)).toContainText(
        /Attributions could not be read/,
      );
    }
    // What live runs cannot supply is one line, not a card each; opening it gives the reasons.
    const notMeasured = page.getByTestId("live-not-measured");
    await expect(notMeasured.locator("summary")).toHaveText(
      /^Not measured for live runs: Largest observed slowdown · Task pass or fail\s*Why$/,
    );
    await notMeasured.locator("summary").click();
    for (const reason of [
      /Largest observed slowdown: .*clean-replay baseline/,
      /Task pass or fail: .*not whether the task passed/,
    ])
      await expect(notMeasured.getByText(reason)).toBeVisible();
    await expect(page.getByText(/^Unavailable — A slowdown/)).toHaveCount(0);
    // The attribution reads failed, so a note says so and no bar claims a measured zero.
    await expect(
      page.getByRole("region", { name: "Coverage notes" }),
    ).toContainText("Attributions could not be read for 2 of 2 sampled runs");
    await expect(page.getByText("Passed", { exact: true })).toHaveCount(0);
  });

  test("scripted attributions show the rule baseline and mark a truncated page as a lower bound", async ({
    page,
    request,
  }) => {
    await registerHomeRun(request, ACME, {
      model: QWEN,
      sequence: 1,
      steps: [{ type: "tool" }],
      attributionRows: 4,
    });
    // One more row than the 256 a page holds, so the worker reports more to read.
    await registerHomeRun(request, ACME, {
      model: QWEN,
      sequence: 2,
      steps: [{ type: "tool" }],
      attributionRows: 257,
    });
    await signUpMember(page, request, MEMBER_EMAIL);
    await page.goto("/");
    await expect(homeHeading(page)).toBeVisible();
    await expect(
      page.getByText("260 of the first 260 attributed steps read (more exist)"),
    ).toBeVisible();
    await expect(page.getByText(/at least 260 of 260/)).toHaveCount(0);
    await expect(
      page.getByRole("region", { name: "Coverage notes" }),
    ).toContainText("1 attribution page holds more rows than were read");
    await expect(
      page.getByText("A rule verdict, not a measured stage count."),
    ).toBeVisible();
    // The promoted model is reported as the model's own reading, apart from the rules.
    await expect(page.getByText("Served model state")).toBeVisible();
  });

  // One test per forged address. With all five in one test, its seven Home loads (each builds the
  // 3D scene) took 16-23 s on CI, close to the 30 s test timeout.
  for (const [name, forgedAddress] of [
    ["another enterprise", (globex: string) => `/?enterprise=${globex}`],
    ["the unassigned scope", () => `/?enterprise=unassigned`],
    [
      "another enterprise and its model",
      (globex: string) => `/?enterprise=${globex}&model=${FOREIGN_MODEL}`,
    ],
    ["another enterprise's model", () => `/?model=${FOREIGN_MODEL}`],
    ["an unknown unlabelled value", () => `/?model=none&unlabelled=maybe`],
  ] as const)
    test(`a forged address naming ${name} changes nothing`, async ({
      page,
      request,
    }) => {
      const { globex } = await seedTwoEnterprises(request);
      await signUpMember(page, request, MEMBER_EMAIL);
      await page.goto("/");
      // textContent, which toHaveText compares against (innerText adds the rows' line breaks).
      const baseline = (await scopeLine(page).textContent()) ?? "";
      const forged = forgedAddress(globex);
      await page.goto(forged);
      await expect(homeHeading(page), forged).toBeVisible();
      await expect(scopeLine(page), forged).toHaveText(baseline);
      const text = await page.locator("body").innerText();
      expect(text, forged).not.toContain(FOREIGN_MODEL);
      expect(text, forged).not.toContain("Globex");
      // The admin's selector is not offered to a member.
      await expect(page.getByLabel("Enterprise"), forged).toHaveCount(0);
    });

  test("a member with no runs sees the empty state, not another enterprise's runs", async ({
    page,
    request,
  }) => {
    const globex = await seedEnterprise(request, "Globex Labs", "globex-labs");
    await registerHomeRun(request, globex, {
      model: FOREIGN_MODEL,
      sequence: 1,
    });
    await signUpMember(page, request, MEMBER_EMAIL);
    await page.goto("/");
    await expect(homeHeading(page)).toBeVisible();
    await expect(
      page.getByText("No runs recorded yet", { exact: true }),
    ).toBeVisible();
    await expect(
      page.getByRole("link", { name: "Open SDK keys" }),
    ).toBeVisible();
    await expect(
      page.getByRole("link", { name: "Open the SDK" }),
    ).toBeVisible();
    await expect(page.locator("body")).not.toContainText(FOREIGN_MODEL);
    await expect(modelSelect(page)).toHaveCount(0);
  });

  test("all-time totals that cannot be read say so and are never shown as zero", async ({
    page,
    request,
  }) => {
    await seedTwoEnterprises(request);
    await signUpMember(page, request, MEMBER_EMAIL);
    await takeAuthLiveCountsDown(request);
    await page.goto("/");
    await expect(homeHeading(page)).toBeVisible();
    await expect(scopeRow(page, "All time")).toHaveText(
      "Unavailable — All-time totals could not be read: The live API responded with HTTP 503.",
    );
    await expect(scopeRow(page, "All time")).not.toContainText("0 runs");
    // The listed runs still render with their own window.
    await expect(scopeRow(page, "Run figures")).toHaveText(
      `All 4 runs · ${WINDOW}`,
    );
    await expect(runStates(page)).toBeVisible();
  });

  test("a worker that cannot list runs shows an unavailable page, not an empty one", async ({
    page,
    request,
  }) => {
    await seedTwoEnterprises(request);
    await signUpMember(page, request, MEMBER_EMAIL);
    await takeAuthLiveListDown(request);
    await page.goto("/");
    await expect(homeHeading(page)).toBeVisible();
    await expect(
      page.getByText("Your recorded runs could not be read"),
    ).toBeVisible();
    await expect(page.getByText("No runs recorded yet")).toHaveCount(0);
    await expect(modelSelect(page)).toHaveCount(0);
  });
});

test.describe("the 3D campus on a member's Home", () => {
  test("shows recorded counts, leaves excess wait unjudged and never says passed", async ({
    page,
    request,
  }) => {
    await seedTwoEnterprises(request);
    await signUpMember(page, request, MEMBER_EMAIL);
    await page.goto("/");
    await expect(homeHeading(page)).toBeVisible();

    // The scene's stage chips are buttons whose names carry the same status as the cards, so
    // the text exists with or without WebGL (headless Chromium may draw the static picture).
    const stages = page.getByRole("list", { name: "Pipeline stages" });
    await expect(stages).toBeVisible();
    const unjudged = "excess wait is not measured for live runs";
    const QWEN_CHIP = "qwen3:1.7b · 2 runs";
    // Qwen3's newest runs: two tool steps in one, one model call in the failed one.
    await expect(
      stages.getByRole("button", { name: /^Agent gateway: 4 runs listed$/ }),
    ).toBeVisible();
    await expect(
      stages.getByRole("button", {
        name: `${QWEN_CHIP}: 1 model call recorded across 2 sampled runs; ${unjudged}`,
      }),
    ).toBeVisible();
    await expect(
      stages.getByRole("button", {
        name: `Retrieval: 0 retrieval calls recorded across 2 sampled runs; ${unjudged}`,
      }),
    ).toBeVisible();
    await expect(
      stages.getByRole("button", {
        name: `CPU tool: 2 tool calls recorded across 2 sampled runs; ${unjudged}`,
      }),
    ).toBeVisible();
    await expect(
      stages.getByRole("button", {
        name: "Complete: 1 of 2 finished runs failed",
      }),
    ).toBeVisible();

    // The legend says what the beads mean and that excess wait is not measured.
    const legend = page.getByRole("list", { name: "Traffic legend" });
    await expect(legend).toHaveText(/Run or step\s*Failed run/);
    // One sentence at 14 px (with or without WebGL), never a "·"-joined fragment.
    const caption = page.getByText(
      /^Recorded runs, not live traffic, with excess wait not measured for live runs(; select a building to see its counts)?\.$/,
    );
    await expect(caption).toBeVisible();
    await expect(caption).toHaveCSS("font-size", "14px");
    await expect(legend).toHaveCSS("font-size", "14px");
    await expect(page.getByText(/\. · select/)).toHaveCount(0);

    // Opening a building shows its facts: not judged, never a baseline claim.
    await stages
      .getByRole("button", { name: new RegExp(`^${QWEN_CHIP}: `) })
      .click();
    // The card renders twice (docked and stacked); one is hidden at any width.
    // The scope lines under the title use the same wording, so they are left out here.
    const card = (text: string) =>
      page
        .getByText(text, { exact: true })
        .locator("visible=true")
        .and(
          page.locator(
            'xpath=//*[not(ancestor-or-self::*[@data-testid="live-home-scope"])]',
          ),
        );
    await expect(card("Not judged")).toBeVisible();
    await expect(card("Excess wait")).toBeVisible();
    // The card says which runs its count covers, in the scope line's words.
    await expect(card("Step figures from")).toBeVisible();
    await expect(card("the newest 2 runs of qwen3:1.7b")).toBeVisible();
    await expect(card("Unavailable")).toBeVisible();

    // None of the dataset campus's wording appears.
    const text = await page.locator("body").innerText();
    expect(text).not.toMatch(/waited beyond|Step with excess wait|Passed run/i);
  });

  test("a member whose runs cannot be read gets no scene", async ({
    page,
    request,
  }) => {
    await seedTwoEnterprises(request);
    await signUpMember(page, request, MEMBER_EMAIL);
    await takeAuthLiveListDown(request);
    await page.goto("/");
    await expect(
      page.getByText("Your recorded runs could not be read"),
    ).toBeVisible();
    await expect(
      page.getByRole("list", { name: "Pipeline stages" }),
    ).toHaveCount(0);
  });
});

test.describe("an admin's Home", () => {
  test("shows the dataset Home without a scope and the enterprise's live Home with one", async ({
    page,
    request,
  }) => {
    await seedTwoEnterprises(request);
    await signInAsAdmin(page);

    // No scope: the project dataset Home (here the dataset is not configured, so its own
    // unavailable state), never the live Home.
    await page.goto("/");
    // The dataset Home's own heading is there (its title, or "Overview" when the dataset is
    // unavailable or has no models), and the live Home's is not.
    await expect(
      page.getByRole("heading", {
        level: 1,
        name: /^(Overview|.+ performance across all runs)$/,
      }),
    ).toBeVisible();
    await expect(homeHeading(page)).toHaveCount(0);
    await expect(page.getByTestId("live-home-scope")).toHaveCount(0);
    await expect(modelSelect(page)).toHaveCount(0);

    // The selector on Home scopes it to one enterprise.
    await page.getByLabel("Enterprise").click();
    await page.getByRole("option", { name: "Acme Research" }).click();
    await expect(page).toHaveURL(new RegExp(`/\\?enterprise=${ACME}$`));
    await expect(homeHeading(page)).toBeVisible();
    await expect(scopeRow(page, "Step figures")).toHaveText(
      "the newest 2 runs of qwen3:1.7b",
    );
    // The admin's all-time count is the chosen enterprise's, not every run.
    await expect(scopeRow(page, "All time")).toHaveText(
      "4 runs · 3 completed · 1 failed · 0 cancelled · Oct 24, 2026",
    );
    await expect(page.locator("body")).not.toContainText(FOREIGN_MODEL);
    // The same scene, from the admin's chosen scope.
    await expect(
      page.getByRole("list", { name: "Pipeline stages" }),
    ).toBeVisible();
    await expect(
      page.getByText(/excess wait not measured for live runs/),
    ).toBeVisible();
    // Switching models keeps the admin's scope.
    await chooseModel(page, /llama3:8b/);
    await expect(page).toHaveURL(
      new RegExp(`/\\?model=llama3%3A8b&enterprise=${ACME}$`),
    );
    await expect(page.getByText("1 step across 1 run")).toBeVisible();
    await expect(
      mainNavigation(page).getByRole("link", { name: "Enterprises" }),
    ).toBeVisible();
  });

  test("typing a scope's first letter on the closed Enterprise selector opens that scope", async ({
    page,
    request,
  }) => {
    await seedTwoEnterprises(request);
    await signInAsAdmin(page);
    await page.goto("/");
    // Radix selects by typeahead without opening the list, so no close follows the choice.
    await page.getByLabel("Enterprise").focus();
    await page.keyboard.press("u");
    await expect(page).toHaveURL(/\/\?enterprise=unassigned$/);
    await expect(page.getByRole("listbox")).toHaveCount(0);
    // Escape on the opened list afterwards changes nothing: no earlier choice is left waiting.
    await page.getByLabel("Enterprise").click();
    await expect(page.getByRole("listbox")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.getByRole("listbox")).toHaveCount(0);
    await expect(page).toHaveURL(/\/\?enterprise=unassigned$/);
  });

  test("the unassigned scope reads as runs recorded before accounts, and an invalid scope keeps the dataset Home", async ({
    page,
    request,
  }) => {
    await seedTwoEnterprises(request);
    await registerHomeRun(request, null, {
      model: "pre-accounts-model",
      sequence: 7,
      steps: [{ type: "tool" }],
    });
    await signInAsAdmin(page);
    await page.goto("/?enterprise=unassigned");
    await expect(homeHeading(page)).toBeVisible();
    // The loading state names the scope with the same sentence. Until React reveals the
    // streamed page, both copies are in the DOM (the streamed one hidden), so wait for the
    // loaded scope lines before looking for the sentence.
    await expect(scopeLine(page)).toBeVisible();
    await expect(
      page.getByText(
        "Unassigned runs, recorded before accounts or by the platform",
      ),
    ).toBeVisible();
    await expect(scopeRow(page, "Run figures")).toHaveText(
      `The only run · ${WINDOW}`,
    );
    await expect(scopeRow(page, "All time")).toHaveText(
      "1 run · 1 completed · 0 failed · 0 cancelled · Oct 24, 2026",
    );
    await expect(scopeRow(page, "Step figures")).toHaveText(
      "the newest run of pre-accounts-model",
    );
    await expect(page.locator("body")).not.toContainText(QWEN);
    for (const invalid of ["garbage", "not-a-uuid", `${ACME}&enterprise=x`]) {
      await page.goto(`/?enterprise=${invalid}`);
      await expect(page.getByTestId("live-home-scope"), invalid).toHaveCount(0);
    }
  });
});
