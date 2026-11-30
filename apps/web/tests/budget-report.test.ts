import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import {
  abbaSide,
  budgetInputs,
  compareRuns,
  CRITERION_1,
  differingBudgetInputs,
  JUDGE_FILES,
  measurementsFromReport,
  median,
  relativeImports,
  validRunsPerSide,
  worseThresholdMs,
  type BudgetRun,
  type Measurement,
} from "../e2e/budget-report";

// The CI budget job's rule, declared on 2026-11-29 for the live run page work (see #116).
// Synthetic timings only.

const FIRST_TAB = {
  page: CRITERION_1.page,
  what: CRITERION_1.what,
  budgetMs: 5_000,
};
const SWITCH = { page: "/live", what: "switch to Timeline", budgetMs: 1_000 };
const LOADING = {
  page: "/live",
  what: "longest task while loading",
  budgetMs: null,
};

type Shape = Omit<Measurement, "ms">;

/** Runs in ABBA order (base, branch, branch, base, …), pair i holding each side's value i. */
function runs(
  values: {
    shape: Shape;
    base: number[];
    branch: number[];
  }[],
): BudgetRun[] {
  const count = Math.max(
    ...values.flatMap((v) => [v.base.length, v.branch.length]),
  );
  const result: BudgetRun[] = [];
  for (let i = 0; i < count; i++)
    for (const order of [2 * i + 1, 2 * i + 2]) {
      const side = abbaSide(order);
      result.push({
        side,
        order,
        measurements: values.flatMap(({ shape, ...bySide }) =>
          bySide[side][i] === undefined
            ? []
            : [{ ...shape, ms: bySide[side][i] }],
        ),
      });
    }
  return result;
}

const rowFor = (comparison: ReturnType<typeof compareRuns>, shape: Shape) =>
  comparison.rows.find(
    (row) => row.page === shape.page && row.what === shape.what,
  );

test("median of odd and even counts", () => {
  assert.equal(median([3, 1, 2]), 2);
  assert.equal(median([4, 1, 3, 2]), 2.5);
  assert.throws(() => median([]));
});

test("criterion 2's allowance is 10% or 100 ms, whichever is larger", () => {
  assert.equal(worseThresholdMs(0), 100);
  assert.equal(worseThresholdMs(300), 100);
  assert.equal(worseThresholdMs(1_000), 100);
  assert.ok(Math.abs(worseThresholdMs(4_414) - 441.4) < 1e-9);
});

test("criterion 1 is the branch median of the /runs/{live} first tab, within 5,000 ms", () => {
  const met = compareRuns(
    runs([
      {
        shape: FIRST_TAB,
        base: [15_000, 14_000, 16_000],
        branch: [4_000, 6_000, 5_000],
      },
    ]),
  );
  assert.equal(met.criterion1, "met"); // median exactly 5,000 ms
  assert.equal(met.accepted, true);

  const missed = compareRuns(
    runs([
      {
        shape: FIRST_TAB,
        base: [4_000, 4_000, 4_000],
        branch: [4_000, 5_001, 6_000],
      },
    ]),
  );
  assert.equal(missed.criterion1, "missed");
  assert.equal(missed.accepted, false);
  // Criterion 1's measurement is not also judged by criterion 2.
  assert.equal(rowFor(missed, FIRST_TAB)?.criterion, 1);
});

test("a measurement is worse only beyond max(10%, 100 ms) over the base median", () => {
  const atLimit = compareRuns(
    runs([
      {
        shape: FIRST_TAB,
        base: [9_000, 9_000, 9_000],
        branch: [4_000, 4_000, 4_000],
      },
      { shape: SWITCH, base: [400, 500, 600], branch: [600, 600, 700] },
    ]),
  );
  // Base median 500 ms, allowance 100 ms: a 600 ms branch median is not worse.
  assert.equal(rowFor(atLimit, SWITCH)?.verdict, "not worse");
  assert.equal(atLimit.criterion2, "not worse");

  const beyond = compareRuns(
    runs([
      {
        shape: FIRST_TAB,
        base: [9_000, 9_000, 9_000],
        branch: [4_000, 4_000, 4_000],
      },
      { shape: SWITCH, base: [400, 500, 600], branch: [601, 601, 700] },
    ]),
  );
  assert.equal(rowFor(beyond, SWITCH)?.verdict, "worse");
  assert.equal(beyond.criterion2, "worse");
  assert.equal(beyond.accepted, false);
});

test("measurements without a budget are reported but not judged", () => {
  const comparison = compareRuns(
    runs([
      {
        shape: FIRST_TAB,
        base: [9_000, 9_000, 9_000],
        branch: [4_000, 4_000, 4_000],
      },
      { shape: LOADING, base: [100, 100, 100], branch: [900, 900, 900] },
    ]),
  );
  assert.equal(rowFor(comparison, LOADING)?.verdict, "not judged");
  assert.equal(comparison.accepted, true);
});

test("missing or inconsistent evidence is incomplete, never a pass", () => {
  const twoRuns = compareRuns(
    runs([{ shape: FIRST_TAB, base: [4_000, 4_000], branch: [4_000, 4_000] }]),
  );
  assert.match(twoRuns.problems.join("\n"), /fewer than 3 runs/);
  assert.equal(twoRuns.criterion1, "incomplete");
  assert.equal(twoRuns.accepted, false);

  const unequal = compareRuns(
    runs([
      {
        shape: FIRST_TAB,
        base: [4_000, 4_000, 4_000, 4_000],
        branch: [4_000, 4_000, 4_000],
      },
      // Without its fourth branch run (the helper would add an empty one).
    ]).filter((run) => !(run.side === "branch" && run.order === 7)),
  );
  assert.match(unequal.problems.join("\n"), /4 base runs and 3 branch runs/);
  assert.equal(unequal.accepted, false);

  // A run that stopped early has no value for a measurement.
  const missing = compareRuns(
    runs([
      {
        shape: FIRST_TAB,
        base: [4_000, 4_000, 4_000],
        branch: [4_000, 4_000, 4_000],
      },
      { shape: SWITCH, base: [500, 500, 500], branch: [500, 500] },
    ]),
  );
  assert.equal(rowFor(missing, SWITCH)?.verdict, "incomplete");
  assert.deepEqual(rowFor(missing, SWITCH)?.branchMs, [500, 500, null]);
  assert.equal(missing.criterion2, "incomplete");
  assert.equal(missing.accepted, false);

  const noCriterion1 = compareRuns(
    runs([{ shape: SWITCH, base: [500, 500, 500], branch: [500, 500, 500] }]),
  );
  assert.equal(noCriterion1.criterion1, "incomplete");

  const changedBudget = compareRuns(
    [
      ...runs([
        {
          shape: FIRST_TAB,
          base: [4_000, 4_000, 4_000],
          branch: [4_000, 4_000, 4_000],
        },
      ]),
    ].map((run) =>
      run.side === "branch"
        ? {
            ...run,
            measurements: run.measurements.map((m) => ({
              ...m,
              budgetMs: 6_000,
            })),
          }
        : run,
    ),
  );
  assert.match(changedBudget.problems.join("\n"), /different budgets/);
  assert.equal(changedBudget.accepted, false);
});

test("a Playwright JSON report yields each test's attached measurements and failures", () => {
  const attached = (measurements: Measurement[]) => ({
    name: "measurements.json",
    contentType: "application/json",
    body: Buffer.from(JSON.stringify(measurements)).toString("base64"),
  });
  const report = {
    config: {},
    suites: [
      {
        title: "large-runs.budget.ts",
        specs: [
          {
            title: "the Runs list",
            tests: [
              {
                results: [
                  {
                    status: "passed",
                    attachments: [attached([{ ...SWITCH, ms: 52 }])],
                  },
                ],
              },
            ],
          },
        ],
        suites: [
          {
            title: "nested",
            specs: [
              {
                title: "a live run's page",
                tests: [
                  {
                    results: [
                      {
                        status: "failed",
                        attachments: [
                          {
                            name: "trace",
                            contentType: "application/zip",
                            path: "/tmp/trace.zip",
                          },
                          attached([{ ...FIRST_TAB, ms: 15_078 }]),
                        ],
                      },
                    ],
                  },
                ],
              },
            ],
          },
        ],
      },
    ],
  };
  const { measurements, notPassed } = measurementsFromReport(report);
  assert.deepEqual(measurements, [
    { ...SWITCH, ms: 52 },
    { ...FIRST_TAB, ms: 15_078 },
  ]);
  assert.deepEqual(notPassed, ["a live run's page"]);
  // A negative timing is not a measurement.
  const invalid = {
    name: "measurements.json",
    contentType: "application/json",
    body: Buffer.from(
      JSON.stringify([{ page: "p", what: "w", ms: -1, budgetMs: null }]),
    ).toString("base64"),
  };
  const spec = {
    title: "x",
    tests: [{ results: [{ status: "passed", attachments: [invalid] }] }],
  };
  assert.throws(() => measurementsFromReport({ suites: [{ specs: [spec] }] }));
});

test("relative imports, re-exports and dynamic imports are found; packages are not", () => {
  const source = `import { a } from "./a";
import type {
  B,
  C,
} from "../tests/b";
export { d } from "./d";
export * from "../../tests/e";
import "./side-effect";
const f = await import("./f");
import { expect } from "@playwright/test";
import path from "node:path";`;
  assert.deepEqual(relativeImports(source), [
    "./a",
    "../tests/b",
    "./d",
    "../../tests/e",
    "./side-effect",
    "./f",
  ]);
});

/** A fake checkout: path → text. */
const checkout = (files: Record<string, string>) => (file: string) =>
  files[file] ?? null;

const BUDGET_FILES = {
  "playwright.budgets.config.ts": 'import base from "./playwright.config";',
  "playwright.config.ts": 'import { PORT } from "./e2e/fixture-control";',
  "e2e/large-runs.budget.ts": 'import { flows } from "./large-run-flows";',
  "e2e/large-run-flows.ts": 'import { run } from "./live-runs";',
  "e2e/live-runs.ts": 'import { TASK } from "../tests/live-fixtures";',
  "tests/live-fixtures.ts": "export const TASK = 1;",
  "e2e/fixture-api.ts": 'import { x } from "./fixture-control";',
  "e2e/fixture-control.ts": "export const PORT = 1;",
  // The judge.
  "../../.github/workflows/budgets.yaml": "on: workflow_dispatch",
  "e2e/budget-ci.ts": 'import { compareRuns } from "./budget-report";',
  "e2e/budget-report.ts": "export const limitMs = 5_000;",
  // Not loaded by the budget measurement.
  "e2e/keyboard.spec.ts": 'import { x } from "./audit";',
  "lib/live-feed-data.ts": "export const app = 1;",
};

test("the budget inputs are every file reachable from the budget entry points", () => {
  assert.deepEqual(budgetInputs(checkout(BUDGET_FILES)), {
    files: [
      "../../.github/workflows/budgets.yaml",
      "e2e/budget-ci.ts",
      "e2e/budget-report.ts",
      "e2e/fixture-api.ts",
      "e2e/fixture-control.ts",
      "e2e/large-run-flows.ts",
      "e2e/large-runs.budget.ts",
      "e2e/live-runs.ts",
      "playwright.budgets.config.ts",
      "playwright.config.ts",
      "tests/live-fixtures.ts",
    ],
    unresolved: [],
  });
});

test("base and branch are comparable only when every budget input is identical", () => {
  // An app change is what is being measured: it does not block the comparison.
  assert.deepEqual(
    differingBudgetInputs(
      checkout(BUDGET_FILES),
      checkout({
        ...BUDGET_FILES,
        "lib/live-feed-data.ts": "export const app = 2;",
      }),
    ),
    [],
  );
  assert.deepEqual(
    differingBudgetInputs(
      checkout(BUDGET_FILES),
      checkout({
        ...BUDGET_FILES,
        "tests/live-fixtures.ts": "export const TASK = 2;",
      }),
    ),
    ["differs: tests/live-fixtures.ts"],
  );
  // A fixture only the branch imports differs too.
  assert.deepEqual(
    differingBudgetInputs(
      checkout(BUDGET_FILES),
      checkout({
        ...BUDGET_FILES,
        "e2e/fixture-control.ts": 'import "./extra"; export const PORT = 1;',
        "e2e/extra.ts": "",
      }),
    ),
    ["differs: e2e/extra.ts", "differs: e2e/fixture-control.ts"],
  );
  const withoutFixtures = Object.fromEntries(
    Object.entries(BUDGET_FILES).filter(
      ([file]) => file !== "tests/live-fixtures.ts",
    ),
  );
  assert.deepEqual(
    differingBudgetInputs(checkout(BUDGET_FILES), checkout(withoutFixtures)),
    [
      "branch: unresolved ../tests/live-fixtures (from e2e/live-runs.ts)",
      "differs: tests/live-fixtures.ts",
    ],
  );
});

test("runs follow ABBA order: base, branch, branch, base, repeating", () => {
  assert.deepEqual([1, 2, 3, 4, 5, 6, 7, 8].map(abbaSide), [
    "base",
    "branch",
    "branch",
    "base",
    "base",
    "branch",
    "branch",
    "base",
  ]);
  // Runs in the old ABAB order are inconsistent evidence.
  const abab = runs([
    {
      shape: FIRST_TAB,
      base: [4_000, 4_000, 4_000],
      branch: [4_000, 4_000, 4_000],
    },
  ]).map((run) => ({
    ...run,
    side: run.order % 2 === 1 ? ("base" as const) : ("branch" as const),
  }));
  const comparison = compareRuns(abab);
  assert.match(
    comparison.problems.join("\n"),
    /run 3 is base, but ABBA order runs branch there/,
  );
  assert.equal(comparison.accepted, false);
});

test("from 3 to 10 runs per commit are allowed", () => {
  assert.deepEqual([2, 3, 10, 11, 3.5, Number.NaN].map(validRunsPerSide), [
    false,
    true,
    true,
    false,
    false,
    false,
  ]);
  const eleven = compareRuns(
    runs([
      {
        shape: FIRST_TAB,
        base: Array(11).fill(4_000),
        branch: Array(11).fill(4_000),
      },
    ]),
  );
  assert.match(eleven.problems.join("\n"), /more than 10 runs per commit/);
  assert.equal(eleven.accepted, false);
});

/** This checkout's apps/web, read as the job reads a checkout. */
const WEB_ROOT = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const real = (file: string) => {
  try {
    return readFileSync(path.join(WEB_ROOT, file), "utf8");
  } catch {
    return null;
  }
};

/** This checkout with one file's text replaced, as a branch that edited it would be. */
function edited(file: string, from: string, to: string) {
  const original = real(file);
  if (original === null || !original.includes(from))
    throw new Error(`${file} does not contain ${from}`);
  return (read: string) =>
    read === file ? original.replace(from, to) : real(read);
}

test("the real budget inputs include the judge: the workflow, its steps and the rule", () => {
  const { files, unresolved } = budgetInputs(real);
  assert.deepEqual(unresolved, []);
  for (const judge of JUDGE_FILES) assert.ok(files.includes(judge), judge);
  assert.ok(files.includes("e2e/large-runs.budget.ts"));
  assert.deepEqual(differingBudgetInputs(real, real), []);
});

test("a branch that edits its own judge is refused", () => {
  for (const [file, from, to] of [
    // Criterion 1's limit.
    ["e2e/budget-report.ts", "limitMs: 5_000", "limitMs: 6_000"],
    // Criterion 2's allowance.
    [
      "e2e/budget-report.ts",
      "beforeMedianMs * 0.1, 100",
      "beforeMedianMs * 0.2, 100",
    ],
    // The minimum number of runs.
    ["e2e/budget-report.ts", "MIN_RUNS_PER_SIDE = 3", "MIN_RUNS_PER_SIDE = 1"],
    // The run order, in the workflow.
    [
      "../../.github/workflows/budgets.yaml",
      'sides="branch base"',
      'sides="base branch"',
    ],
    // The step that judges.
    ["e2e/budget-ci.ts", "if (comparison.problems.length > 0", "if (false"],
  ] as const)
    assert.deepEqual(
      differingBudgetInputs(real, edited(file, from, to)),
      [`differs: ${file}`],
      `${file}: ${from}`,
    );
});
