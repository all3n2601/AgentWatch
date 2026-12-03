import { expect, test, type Page } from "@playwright/test";
import { signInAsAdmin, signUpMember } from "./auth-helpers";
import {
  pathReport,
  SECOND_SLOW_RUN_ID,
  SLOW_RUN_ID,
  slowRunReport,
} from "./fixtures/analysis";
import {
  registerHomeRun,
  resetAuthFixture,
  scriptAnalysis,
  SEEDED_ENTERPRISE,
  seedEnterprise,
} from "./identity-control";

// "Unusually slow runs" and "Passed vs failed paths" on the enterprise Home, against the scripted
// worker with web auth `required`. Every report is synthetic test data scripted per scope; the
// scope itself is decided by the fixture the way the worker's `read_scope` decides it.

const MEMBER_EMAIL = "member@acme.test";
const ACME = SEEDED_ENTERPRISE.enterpriseId;
/** A task only the other enterprise's report names, so any leak is a visible string. */
const FOREIGN_TASK = "globex-secret-task";

test.beforeEach(async ({ request }) => resetAuthFixture(request));

const slowRuns = (page: Page) => page.getByTestId("slow-runs");
const runPaths = (page: Page) => page.getByTestId("run-paths");
const homeHeading = (page: Page) =>
  page.getByRole("heading", { level: 1, name: "Home" });

/** Acme's slow runs and paths: the first read lists the tasks, the second compares one. */
async function scriptAcme(
  request: Parameters<typeof scriptAnalysis>[0],
  scope = ACME,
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

test.describe("unusually slow runs on a member's Home", () => {
  test("leads with the real numbers, splits the extra time and links each run's timeline", async ({
    page,
    request,
  }) => {
    await scriptAcme(request);
    await signUpMember(page, request, MEMBER_EMAIL);
    await expect(homeHeading(page)).toBeVisible();

    const section = slowRuns(page);
    await expect(
      section.getByRole("heading", { name: "Unusually slow runs" }),
    ).toBeVisible();
    await expect(section.getByTestId("slow-runs-lead")).toHaveText(
      "2 runs were unusually slow; 91% of their 13.2 seconds of extra time was the model working longer.",
    );
    // The rule is said in words, from the worker's constants.
    await expect(section).toContainText(
      "slower than 95% of runs of the same task, on the same model server with the same limit setting, and more than twice their typical (median) time",
    );
    // The bar is described in a full sentence for assistive technology.
    await expect(section.locator("figcaption").first()).toHaveText(
      /^Where the 13\.2 seconds of extra time went: /,
    );
    const list = section.getByRole("list", { name: "The slowest runs" });
    await expect(list.getByRole("listitem")).toHaveCount(2);
    await expect(list.getByRole("listitem").first()).toContainText(
      "fix-slug-case: 10.5 seconds, typical 1.5 seconds",
    );
    await expect(list.getByRole("listitem").first()).toContainText(
      "Slowest step: Model call 1, 9.0 seconds (typical 1 second).",
    );
    await expect(
      section.getByRole("link", { name: "Open the timeline of slow run 1" }),
    ).toHaveAttribute("href", `/runs/${SLOW_RUN_ID}?tab=timeline`);
    await expect(
      section.getByRole("link", { name: "Open the timeline of slow run 2" }),
    ).toHaveAttribute("href", `/runs/${SECOND_SLOW_RUN_ID}?tab=timeline`);
    // The vLLM queue estimate is labelled as one and kept out of the measured parts.
    await expect(section.getByTestId("slow-runs-estimate")).toContainText(
      "Estimate, shared by overlapping runs",
    );
    await expect(section.getByTestId("slow-runs-small-groups")).toHaveText(
      "Not enough runs of these tasks to judge: fix-retry-delay, on ollama, no limit set (4 runs).",
    );

    // The timeline link is reachable from the keyboard.
    const link = section.getByRole("link", {
      name: "Open the timeline of slow run 1",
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
    await page.goto(`/?enterprise=${globex}`);
    await expect(slowRuns(page).getByTestId("slow-runs-lead")).toContainText(
      "2 runs were unusually slow",
    );
    await expect(runPaths(page).getByTestId("run-paths-lead")).toContainText(
      "On fix-window-count, 12 runs passed and 5 failed.",
    );
    await expect(page.locator("body")).not.toContainText(FOREIGN_TASK);
  });

  test("a scope with no ended runs says so in both sections", async ({
    page,
    request,
  }) => {
    await signUpMember(page, request, MEMBER_EMAIL);
    await expect(slowRuns(page).getByTestId("slow-runs-lead")).toHaveText(
      "No run has ended in this scope yet, so there is nothing to judge.",
    );
    await expect(
      runPaths(page).getByText("Nothing to compare yet"),
    ).toBeVisible();
  });

  test("analyses that cannot be read say so and leave the rest of the Home in place", async ({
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
    await signUpMember(page, request, MEMBER_EMAIL);
    await expect(homeHeading(page)).toBeVisible();
    await expect(
      slowRuns(page).getByText("Unusually slow runs could not be read"),
    ).toBeVisible();
    await expect(
      runPaths(page).getByText("Passed and failed paths could not be read"),
    ).toBeVisible();
    // Unavailable is never shown as an empty analysis.
    await expect(
      page.getByText("No run has ended in this scope yet"),
    ).toHaveCount(0);
    await expect(page.getByText("Nothing to compare yet")).toHaveCount(0);
    await expect(page.getByTestId("live-home-scope")).toBeVisible();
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
    await signUpMember(page, request, MEMBER_EMAIL);
    await expect(slowRuns(page).getByTestId("slow-runs-lead")).toContainText(
      "2 runs were unusually slow",
    );
    await expect(
      runPaths(page).getByText("Passed and failed paths could not be read"),
    ).toBeVisible();
  });
});

test.describe("passed vs failed paths on a member's Home", () => {
  test("sets the two most common paths side by side with the differences in words", async ({
    page,
    request,
  }) => {
    await scriptAcme(request);
    await signUpMember(page, request, MEMBER_EMAIL);
    const section = runPaths(page);
    await expect(section.getByTestId("run-paths-lead")).toHaveText(
      "On fix-window-count, 12 runs passed and 5 failed. Compared with the most common passed path, the most common failed path (4 runs) skipped “Read file 2” and added “Write another fix”, which failed.",
    );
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
    // Only tasks with at least one passed and one failed run are offered.
    const tasks = section.getByRole("navigation", { name: "Task to compare" });
    await expect(tasks.getByRole("link")).toHaveCount(2);
    await expect(
      tasks.getByRole("link", { name: /fix-window-count/ }),
    ).toHaveAttribute("aria-current", "page");
    await expect(section).not.toContainText("fix-always-passes");
  });

  test("the model server links narrow the comparison and say when nothing is left to compare", async ({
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
    await signUpMember(page, request, MEMBER_EMAIL);
    const servers = runPaths(page).getByRole("navigation", {
      name: "Model server",
    });
    await servers.getByRole("link", { name: /Only vllm/ }).click();
    await expect(page).toHaveURL(/\/\?task=fix-window-count&server=vllm$/);
    await expect(runPaths(page).getByTestId("run-paths-lead")).toHaveText(
      "Nothing to compare for fix-window-count on vllm: it needs at least one passed and one failed run.",
    );
    await expect(
      servers.getByRole("link", { name: /Only vllm/ }),
    ).toHaveAttribute("aria-current", "page");
    await servers.getByRole("link", { name: "Every model server" }).click();
    await expect(page).toHaveURL(/\/\?task=fix-window-count$/);
    await expect(runPaths(page).getByRole("table")).toBeVisible();
  });
});

test.describe("run analyses in an admin's chosen scope", () => {
  test("show the chosen enterprise's reports and keep the scope on every link", async ({
    page,
    request,
  }) => {
    await scriptAcme(request);
    await signInAsAdmin(page);
    await page.goto(`/?enterprise=${ACME}`);
    await expect(slowRuns(page).getByTestId("slow-runs-lead")).toContainText(
      "2 runs were unusually slow",
    );
    const task = runPaths(page)
      .getByRole("navigation", { name: "Task to compare" })
      .getByRole("link", { name: /fix-window-count/ });
    await expect(task).toHaveAttribute(
      "href",
      `/?enterprise=${ACME}&task=fix-window-count`,
    );

    // The unassigned scope has its own (here empty) reports, not Acme's.
    await page.goto("/?enterprise=unassigned");
    await expect(slowRuns(page).getByTestId("slow-runs-lead")).toHaveText(
      "No run has ended in this scope yet, so there is nothing to judge.",
    );
    await expect(
      runPaths(page).getByText("Nothing to compare yet"),
    ).toBeVisible();
  });
});
