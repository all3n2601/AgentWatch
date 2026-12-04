import { expect, test, type Page } from "@playwright/test";
import { mainNavigation, signInAsAdmin, signUpMember } from "./auth-helpers";
import {
  pathReport,
  SECOND_SLOW_RUN_ID,
  SLOW_RUN_ID,
  slowRunReport,
} from "./fixtures/analysis";
import {
  authFixtureRequestPaths,
  registerHomeRun,
  resetAuthFixture,
  scriptAnalysis,
  SEEDED_ENTERPRISE,
  seedEnterprise,
} from "./identity-control";

// The Analysis page ("Unusually slow runs" and "Passed vs failed paths"), against the scripted
// worker with web auth `required`. Every report is synthetic test data scripted per scope; the
// scope itself is decided by the fixture the way the worker's `read_scope` decides it.

const MEMBER_EMAIL = "member@acme.test";
const ACME = SEEDED_ENTERPRISE.enterpriseId;
/** A task only the other enterprise's report names, so any leak is a visible string. */
const FOREIGN_TASK = "globex-secret-task";

test.beforeEach(async ({ request }) => resetAuthFixture(request));

const slowRuns = (page: Page) => page.getByTestId("slow-runs");
const runPaths = (page: Page) => page.getByTestId("run-paths");
const analysisHeading = (page: Page) =>
  page.getByRole("heading", { level: 1, name: "Analysis" });
const taskMenu = (page: Page) =>
  runPaths(page).getByRole("combobox", { name: "Task" });
const serverMenu = (page: Page) =>
  runPaths(page).getByRole("combobox", { name: "Model server" });

/** Acme's slow runs and paths: the first read lists the tasks, the second compares one. */
async function scriptAcme(
  request: Parameters<typeof scriptAnalysis>[0],
  /** A scope key (fixture-identity.ts `scopeKey`): an enterprise id, "unassigned" or "all". */
  scope: string = ACME,
) {
  await scriptAnalysis(request, {
    kind: "slow-runs",
    scope,
    body: slowRunReport(),
  });
  await scriptAnalysis(request, {
    kind: "paths",
    scope,
    body: pathReport({ task_id: null, comparable: false, comparison: null }),
  });
  await scriptAnalysis(request, {
    kind: "paths",
    scope,
    task: "fix-window-count",
    body: pathReport(),
  });
}

/** Another enterprise whose reports name a task Acme never ran. */
async function scriptGlobex(request: Parameters<typeof scriptAnalysis>[0]) {
  const globex = await seedEnterprise(request, "Globex Labs", "globex-labs");
  const foreign = slowRunReport();
  await scriptAnalysis(request, {
    kind: "slow-runs",
    scope: globex,
    body: {
      ...foreign,
      runs: foreign.runs.map((run) => ({
        ...run,
        group: { ...run.group, task_id: FOREIGN_TASK },
      })),
    },
  });
  await scriptAnalysis(request, {
    kind: "paths",
    scope: globex,
    body: pathReport({
      tasks: [{ task_id: FOREIGN_TASK, passed: 3, failed: 2 }],
      task_id: null,
      comparison: null,
    }),
  });
  return globex;
}

/** Signs a new Acme member up and opens Analysis from the side navigation. */
async function openAsMember(
  page: Page,
  request: Parameters<typeof scriptAnalysis>[0],
) {
  await signUpMember(page, request, MEMBER_EMAIL);
  await mainNavigation(page)
    .getByRole("link", { name: "Analysis", exact: true })
    .click();
  await expect(page).toHaveURL(/\/analysis$/);
  await expect(analysisHeading(page)).toBeVisible();
}

test.describe("the Analysis page for a member", () => {
  test("is its own page in the navigation, and Home reads no analysis", async ({
    page,
    request,
  }) => {
    await scriptAcme(request);
    await signUpMember(page, request, MEMBER_EMAIL);
    await expect(
      page.getByRole("heading", { level: 1, name: "Home" }),
    ).toBeVisible();
    await expect(slowRuns(page)).toHaveCount(0);
    await expect(runPaths(page)).toHaveCount(0);
    expect(
      (await authFixtureRequestPaths(request)).filter((path) =>
        path.startsWith("/v1/live/analysis"),
      ),
    ).toEqual([]);

    const link = mainNavigation(page).getByRole("link", {
      name: "Analysis",
      exact: true,
    });
    await link.click();
    await expect(page).toHaveURL(/\/analysis$/);
    await expect(link).toHaveAttribute("aria-current", "page");
    await expect(page).toHaveTitle(/^Analysis/);
    await expect(analysisHeading(page)).toBeVisible();
    await expect(
      page.getByText(
        "Unusually slow runs and passed vs failed paths in the runs of Acme Research",
      ),
    ).toBeVisible();
    await page.getByRole("button", { name: "About this page" }).click();
    await expect(page.getByRole("tooltip")).toContainText(
      "newest 10,000 completed and failed runs",
    );
  });

  test("the summary answers both questions with the real numbers and links to each section", async ({
    page,
    request,
  }) => {
    await scriptAcme(request);
    await openAsMember(page, request);
    const slow = page.getByTestId("slow-runs-digest");
    await expect(slow).toContainText("2 of 65 runs judged were unusually slow");
    await expect(slow).toContainText(
      "89% of the 13.5 seconds of extra time the slower parts added was the model working longer.",
    );
    await expect(
      slow.getByRole("link", { name: "See where the extra time went" }),
    ).toHaveAttribute("href", "#slow-runs");
    const paths = page.getByTestId("run-paths-digest");
    await expect(paths).toContainText(
      "5 of 17 runs of fix-window-count failed",
    );
    await expect(
      paths.getByRole("link", { name: "See the steps side by side" }),
    ).toHaveAttribute("href", "#run-paths");
  });

  test("slow runs lead with the real numbers, label the chart directly and link each timeline", async ({
    page,
    request,
  }) => {
    await scriptAcme(request);
    await openAsMember(page, request);

    const section = slowRuns(page);
    await expect(
      section.getByRole("heading", { name: "Unusually slow runs" }),
    ).toBeVisible();
    await expect(section.getByTestId("slow-runs-lead")).toHaveText(
      "2 runs were unusually slow; 89% of the 13.5 seconds of extra time the slower parts added was the model working longer.",
    );
    // The rule is said in words, from the worker's constants.
    await expect(section).toContainText(
      "slower than 95% of the completed runs of the same task, on the same model server with the same limit setting, and more than twice their typical (median) time",
    );
    // The baseline is completed runs only, so quick failures and cancellations cannot lower it.
    await expect(section).toContainText(
      "Completed and failed runs are judged against them; cancelled runs are left out",
    );
    // Each chart has its own "How to read this" line.
    await expect(section.getByText("How to read this:")).toHaveCount(2);
    // Each part's bar carries its own name and seconds in words: no legend to look up.
    const chart = section.getByRole("list", {
      name: /^Where the 13\.5 seconds of extra time the slower parts added went: .*\(89%\).*$/,
    });
    await expect(chart.getByRole("listitem")).toHaveCount(2);
    await expect(chart.getByRole("listitem").first()).toHaveText(
      "Model working12.0 seconds (89%)",
    );
    await expect(chart.getByRole("listitem").nth(1)).toHaveText(
      "Waiting for a runner slot1.5 seconds (11%)",
    );
    await expect(section).toContainText(
      "Not drawn, because they saved time: over all slow runs, tools was 0.30 seconds quicker than typical.",
    );
    const list = section.getByRole("list", { name: "The slowest runs" });
    await expect(list.locator(":scope > li")).toHaveCount(2);
    const first = list.locator(":scope > li").first();
    // Each run heads with its run time, then its extra and how many times normal.
    await expect(first.getByTestId("slow-run-headline")).toHaveText(
      "10.5 seconds9.0 seconds extra · 7× normal",
    );
    // Screen readers get the same split as one sentence.
    await expect(first.getByTestId("slow-run-lead")).toHaveText(
      "Took 10.5 seconds: a normal run of this task takes 1.5 seconds, so 9.0 seconds were extra (about 7 times normal).",
    );
    // Two brackets over the bar name its normal and extra time in text, not by colour alone.
    await expect(
      first.getByText("normal 1.5 seconds", { exact: true }).filter({
        visible: true,
      }),
    ).toHaveCount(1);
    await expect(
      first.getByText("extra 9.0 seconds", { exact: true }).filter({
        visible: true,
      }),
    ).toHaveCount(1);
    // The key under the bar names each part of the extra time, largest first.
    await expect(first.getByRole("figure")).toHaveAccessibleName(
      /^Model working\s*8\.0 seconds\s*Waiting for a runner slot\s*1 second$/,
    );
    // The slowest step is kept, quieter, behind the row's Details.
    const details = first.locator("summary");
    await expect(
      first.getByText(
        "Slowest step: Model call 1, 9.0 seconds (normal 1 second).",
      ),
    ).toBeHidden();
    await details.click();
    await expect(
      first.getByText(
        "Slowest step: Model call 1, 9.0 seconds (normal 1 second).",
      ),
    ).toBeVisible();
    // A part that saved time is said in words, with what it does to the bar.
    await expect(list.locator(":scope > li").nth(1)).toContainText(
      "Tools was 0.30 seconds quicker than normal, so the outlined part is 0.30 seconds shorter than a normal run and the coloured parts add up to 0.30 seconds more than the extra.",
    );
    await expect(
      section.getByRole("link", { name: "Open timeline of slow run 1" }),
    ).toHaveAttribute("href", `/runs/${SLOW_RUN_ID}?tab=timeline`);
    await expect(
      section.getByRole("link", { name: "Open timeline of slow run 2" }),
    ).toHaveAttribute("href", `/runs/${SECOND_SLOW_RUN_ID}?tab=timeline`);
    // The vLLM queue estimate is labelled as one and kept out of the measured parts.
    await expect(section.getByTestId("slow-runs-estimate")).toContainText(
      "Estimate, shared by overlapping runs",
    );
    await expect(section.getByTestId("slow-runs-small-groups")).toHaveText(
      "Not enough completed runs of these tasks to judge: fix-retry-delay, on ollama, no limit set (4 runs, 3 completed).",
    );

    // The timeline link is reachable from the keyboard.
    const link = section.getByRole("link", {
      name: "Open timeline of slow run 1",
    });
    await link.focus();
    await expect(link).toBeFocused();
  });

  test("a member reads only their enterprise's analyses, whatever ?enterprise= says", async ({
    page,
    request,
  }) => {
    await scriptAcme(request);
    const globex = await scriptGlobex(request);
    await signUpMember(page, request, MEMBER_EMAIL);
    await page.goto(`/analysis?enterprise=${globex}`);
    await expect(slowRuns(page).getByTestId("slow-runs-lead")).toContainText(
      "2 runs were unusually slow",
    );
    await expect(runPaths(page).getByTestId("run-paths-lead")).toContainText(
      "On fix-window-count, 12 runs passed and 5 failed.",
    );
    await expect(
      page.getByText(/passed vs failed paths in the runs of Acme Research/),
    ).toBeVisible();
    await expect(page.locator("body")).not.toContainText(FOREIGN_TASK);
    await expect(page.locator("body")).not.toContainText("Globex");
  });

  test("a scope with no ended runs says so in the summary and both sections", async ({
    page,
    request,
  }) => {
    await openAsMember(page, request);
    await expect(slowRuns(page).getByTestId("slow-runs-lead")).toHaveText(
      "No run has completed or failed in this scope yet, so there is nothing to judge.",
    );
    await expect(
      runPaths(page).getByText("Nothing to compare yet"),
    ).toBeVisible();
    await expect(page.getByTestId("slow-runs-digest")).toContainText(
      "Nothing to judge yet",
    );
    await expect(page.getByTestId("run-paths-digest")).toContainText(
      "Nothing to compare yet",
    );
    // Neither the summary nor a section invents a figure for an empty scope.
    await expect(page.getByRole("main")).not.toContainText(/\b0 seconds\b/);
    await expect(page.getByRole("main")).not.toContainText("0%");
  });

  test("analyses that cannot be read say so and are never shown as empty", async ({
    page,
    request,
  }) => {
    await scriptAnalysis(request, {
      kind: "slow-runs",
      scope: ACME,
      status: 503,
      body: { detail: "Database unavailable" },
    });
    await scriptAnalysis(request, {
      kind: "paths",
      scope: ACME,
      status: 503,
      body: { detail: "Database unavailable" },
    });
    await registerHomeRun(request, ACME, {
      model: "qwen3:1.7b",
      sequence: 1,
      steps: [{ type: "tool" }],
    });
    await openAsMember(page, request);
    await expect(
      slowRuns(page).getByText("Unusually slow runs could not be read"),
    ).toBeVisible();
    await expect(
      runPaths(page).getByText("Passed and failed paths could not be read"),
    ).toBeVisible();
    for (const digest of ["slow-runs-digest", "run-paths-digest"])
      await expect(page.getByTestId(digest)).toContainText("Could not be read");
    // Unavailable is never shown as an empty analysis.
    await expect(
      page.getByText("No run has completed or failed in this scope yet"),
    ).toHaveCount(0);
    await expect(page.getByText("Nothing to compare yet")).toHaveCount(0);
  });

  test("one failed analysis does not hide the other", async ({
    page,
    request,
  }) => {
    await scriptAcme(request);
    await scriptAnalysis(request, {
      kind: "paths",
      scope: ACME,
      task: "fix-window-count",
      status: 503,
      body: { detail: "Database unavailable" },
    });
    await openAsMember(page, request);
    await expect(slowRuns(page).getByTestId("slow-runs-lead")).toContainText(
      "2 runs were unusually slow",
    );
    await expect(
      runPaths(page).getByText("Passed and failed paths could not be read"),
    ).toBeVisible();
  });
});

test.describe("passed vs failed paths for a member", () => {
  test("sets the two most common paths side by side with the differences in words", async ({
    page,
    request,
  }) => {
    await scriptAcme(request);
    await openAsMember(page, request);
    const section = runPaths(page);
    await expect(section.getByTestId("run-paths-lead")).toHaveText(
      "On fix-window-count, 12 runs passed and 5 failed. Compared with the most common passed path, the most common failed path (4 runs) skipped “Read file 2” and added “Write another fix”, which failed.",
    );
    await expect(section.getByText("How to read this:")).toBeVisible();
    const table = section.getByRole("table");
    await expect(
      table.getByRole("columnheader", { name: /Passed runs/ }),
    ).toContainText("10 runs");
    await expect(
      table.getByRole("columnheader", { name: /Failed runs/ }),
    ).toContainText("4 runs");
    // Five aligned steps; a skipped step sits on its own row, and differing rows are labelled.
    await expect(table.getByRole("rowheader")).toHaveCount(5);
    await expect(table.locator("tr[data-difference]")).toHaveCount(2);
    await expect(table).toContainText(
      "The difference: failed runs never read file 2",
    );
    await expect(table).toContainText(
      "The difference: only failed runs wrote another fix, and that step failed",
    );
    await expect(table.getByText("(skipped)")).toHaveCount(2);
    await expect(table).toContainText("Only one patch per file is allowed");
    await expect(section.getByTestId("run-paths-footnote")).toHaveText(
      "Not drawn: 2 passed runs took another path (2 runs); 1 failed run took another path (1 run).",
    );
    await expect(
      section.getByRole("heading", { name: "What it doesn't prove" }),
    ).toBeVisible();
    await expect(section).toContainText(
      "This is an observed difference, not a proven cause",
    );
    // A menu, not chips: only tasks with at least one passed and one failed run are offered.
    await expect(taskMenu(page)).toContainText(
      "fix-window-count: 12 passed, 5 failed",
    );
    await expect(section.getByRole("link", { name: /passed,/ })).toHaveCount(0);
    await taskMenu(page).click();
    await expect(page.getByRole("option")).toHaveText([
      "fix-window-count: 12 passed, 5 failed",
      "fix-config: 9 passed, 3 failed",
    ]);
    await page.keyboard.press("Escape");
    await expect(page).toHaveURL(/\/analysis$/);
  });

  test("the task and model server menus keep their choice in the URL across a reload", async ({
    page,
    request,
  }) => {
    await scriptAcme(request);
    await scriptAnalysis(request, {
      kind: "paths",
      scope: ACME,
      task: "fix-window-count",
      model_server: "vllm",
      body: pathReport({ model_server: "vllm", comparison: null }),
    });
    await scriptAnalysis(request, {
      kind: "paths",
      scope: ACME,
      task: "fix-config",
      body: pathReport({
        task_id: "fix-config",
        server_outcomes: [{ model_server: "ollama", passed: 9, failed: 3 }],
        comparison: null,
      }),
    });
    await openAsMember(page, request);

    await serverMenu(page).click();
    await page.getByRole("option", { name: /^Only vllm/ }).click();
    await expect(page).toHaveURL(
      /\/analysis\?task=fix-window-count&server=vllm$/,
    );
    await expect(runPaths(page).getByTestId("run-paths-lead")).toHaveText(
      "Nothing to compare for fix-window-count on vllm: it needs at least one passed and one failed run.",
    );
    await page.reload();
    await expect(serverMenu(page)).toContainText(
      "Only vllm: 0 passed, 4 failed",
    );
    await expect(runPaths(page).getByTestId("run-paths-lead")).toContainText(
      "on vllm",
    );

    await serverMenu(page).click();
    await page.getByRole("option", { name: "Every model server" }).click();
    await expect(page).toHaveURL(/\/analysis\?task=fix-window-count$/);
    await expect(runPaths(page).getByRole("table")).toBeVisible();

    // A new task drops the previous task's model server; one server leaves no server menu.
    await taskMenu(page).click();
    await page.getByRole("option", { name: /^fix-config/ }).click();
    await expect(page).toHaveURL(/\/analysis\?task=fix-config$/);
    await expect(taskMenu(page)).toContainText(
      "fix-config: 9 passed, 3 failed",
    );
    await expect(serverMenu(page)).toHaveCount(0);

    // The menus work from the keyboard too. The open list ignores keys during its opening
    // animation, so the arrow is pressed until the first option has focus (it stays there).
    await taskMenu(page).focus();
    await page.keyboard.press("Enter");
    await expect(page.getByRole("listbox")).toBeVisible();
    await expect(async () => {
      await page.keyboard.press("ArrowUp");
      await expect(
        page.getByRole("option", { name: /^fix-window-count/ }),
      ).toBeFocused({ timeout: 250 });
    }).toPass();
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/\/analysis\?task=fix-window-count$/);
  });
});

test.describe("the Analysis page in an admin's chosen scope", () => {
  test("shows the chosen enterprise's reports and keeps the scope on every choice", async ({
    page,
    request,
  }) => {
    await scriptAcme(request);
    await signInAsAdmin(page);
    await page.goto(`/analysis?enterprise=${ACME}`);
    await expect(
      page.getByText(/passed vs failed paths in the runs of Acme Research/),
    ).toBeVisible();
    await expect(slowRuns(page).getByTestId("slow-runs-lead")).toContainText(
      "2 runs were unusually slow",
    );
    // The enterprise selector is offered here, as on Home, Runs and Live.
    await expect(
      page.getByRole("combobox", { name: "Enterprise" }),
    ).toContainText("Acme Research");
    await taskMenu(page).click();
    await page.getByRole("option", { name: /^fix-config/ }).click();
    await expect(page).toHaveURL(
      new RegExp(`/analysis\\?enterprise=${ACME}&task=fix-config$`),
    );

    // The unassigned scope has its own (here empty) reports, not Acme's.
    await page.goto("/analysis?enterprise=unassigned");
    await expect(
      page.getByText(/passed vs failed paths in the unassigned runs/),
    ).toBeVisible();
    await expect(slowRuns(page).getByTestId("slow-runs-lead")).toHaveText(
      "No run has completed or failed in this scope yet, so there is nothing to judge.",
    );
    await expect(
      runPaths(page).getByText("Nothing to compare yet"),
    ).toBeVisible();
  });

  test("without a scope an admin reads every enterprise, and changing scope drops the task", async ({
    page,
    request,
  }) => {
    await scriptAcme(request, "all");
    await scriptAcme(request);
    await signInAsAdmin(page);
    await page.goto("/analysis?task=fix-window-count");
    await expect(
      page.getByText(/passed vs failed paths in every enterprise's runs/),
    ).toBeVisible();
    await expect(runPaths(page).getByTestId("run-paths-lead")).toContainText(
      "On fix-window-count",
    );
    await page.getByRole("combobox", { name: "Enterprise" }).click();
    await page.getByRole("option", { name: "Acme Research" }).click();
    await expect(page).toHaveURL(new RegExp(`/analysis\\?enterprise=${ACME}$`));
    await expect(analysisHeading(page)).toBeVisible();
  });
});
