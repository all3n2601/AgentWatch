import path from "node:path";
import { z } from "zod";

// The CI budget job (.github/workflows/budgets.yaml) measures the large-run budgets on the
// dispatched branch and on its merge base, alternately on one runner. This module holds the
// job's logic, kept free of I/O so it can be unit tested (tests/budget-report.test.ts):
// - which files the budget measurement depends on, so the job can refuse to compare runs
//   whose budget spec or fixtures differ;
// - reading each run's measurements from Playwright's JSON report;
// - the acceptance rule declared on 2026-11-29 for the live run page work (see #116; its plan,
//   docs/superpowers/plans/2026-11-29-live-run-page-first-render.md, arrives with that PR).

// ---------------------------------------------------------------------------------------------
// Budget inputs

/**
 * The judge: the workflow, its command-line steps, and this module (the acceptance rule, the
 * run order, the run limits), relative to apps/web. They must be identical in base and branch,
 * so a branch can't change the rule it is judged by.
 */
export const JUDGE_FILES = [
  "../../.github/workflows/budgets.yaml",
  "e2e/budget-ci.ts",
  "e2e/budget-report.ts",
] as const;

/**
 * Where the budget inputs start, relative to apps/web: the budget config (which imports the
 * shared config), the budget spec, the fixture API the config starts as a web server, and the
 * judge.
 */
export const BUDGET_ENTRY_POINTS = [
  "playwright.budgets.config.ts",
  "e2e/large-runs.budget.ts",
  "e2e/fixture-api.ts",
  ...JUDGE_FILES,
] as const;

/** Relative module specifiers in import, export-from and dynamic import statements. */
const RELATIVE_IMPORT =
  /(?:\b(?:import|export)\b[^;'"]*?\bfrom\s*|\bimport\s*\(\s*|\bimport\s+)["'](\.{1,2}\/[^"']+)["']/g;

/** The relative specifiers `source` imports or re-exports. */
export function relativeImports(source: string): string[] {
  return [...source.matchAll(RELATIVE_IMPORT)].map((match) => match[1]);
}

/**
 * Every file the budget measurement loads, found by following relative imports from
 * BUDGET_ENTRY_POINTS. `read` returns a file's text by its path relative to apps/web, or null
 * when there is no such file. `unresolved` lists imports that match no file.
 */
export function budgetInputs(read: (file: string) => string | null): {
  files: string[];
  unresolved: string[];
} {
  const files = new Map<string, string>();
  const unresolved: string[] = [];
  const pending: string[] = [...BUDGET_ENTRY_POINTS];
  for (let file = pending.pop(); file !== undefined; file = pending.pop()) {
    if (files.has(file)) continue;
    const source = read(file);
    if (source === null) {
      unresolved.push(file);
      continue;
    }
    files.set(file, source);
    for (const specifier of relativeImports(source)) {
      const target = path.posix.join(path.posix.dirname(file), specifier);
      const resolved = [
        target,
        `${target}.ts`,
        `${target}.tsx`,
        `${target}/index.ts`,
      ].find((candidate) => files.has(candidate) || read(candidate) !== null);
      if (resolved === undefined)
        unresolved.push(`${specifier} (from ${file})`);
      else pending.push(resolved);
    }
  }
  return { files: [...files.keys()].sort(), unresolved };
}

/**
 * The budget inputs that differ between two checkouts: files whose text differs, or that only
 * one of them has. Empty when the measurement is the same for both.
 */
export function differingBudgetInputs(
  readBase: (file: string) => string | null,
  readBranch: (file: string) => string | null,
): string[] {
  const base = budgetInputs(readBase);
  const branch = budgetInputs(readBranch);
  const problems = [
    ...base.unresolved.map((file) => `base: unresolved ${file}`),
    ...branch.unresolved.map((file) => `branch: unresolved ${file}`),
  ];
  const all = [...new Set([...base.files, ...branch.files])].sort();
  for (const file of all)
    if (readBase(file) !== readBranch(file)) problems.push(`differs: ${file}`);
  return problems;
}

// ---------------------------------------------------------------------------------------------
// Measurements from a Playwright JSON report

/** One measurement as large-runs.budget.ts attaches it ("measurements.json"). */
export const measurementSchema = z.object({
  page: z.string(),
  what: z.string(),
  ms: z.number().finite().nonnegative(),
  budgetMs: z.number().finite().positive().nullable(),
});
export type Measurement = z.infer<typeof measurementSchema>;

const attachmentSchema = z.object({
  name: z.string(),
  contentType: z.string(),
  /** Base64, for attachments made from a body rather than a file. */
  body: z.string().optional(),
});
const specSchema = z.object({
  title: z.string(),
  tests: z.array(
    z.object({
      results: z.array(
        z.object({
          status: z.string(),
          attachments: z.array(attachmentSchema),
        }),
      ),
    }),
  ),
});
type Suite = { specs?: z.infer<typeof specSchema>[]; suites?: Suite[] };
const suiteSchema: z.ZodType<Suite> = z.lazy(() =>
  z.object({
    specs: z.array(specSchema).optional(),
    suites: z.array(suiteSchema).optional(),
  }),
);
const reportSchema = z.object({ suites: z.array(suiteSchema) });

/** One run's measurements, and the titles of tests that did not pass (a budget miss fails). */
export function measurementsFromReport(report: unknown): {
  measurements: Measurement[];
  notPassed: string[];
} {
  const measurements: Measurement[] = [];
  const notPassed: string[] = [];
  const visit = (suite: Suite) => {
    for (const spec of suite.specs ?? [])
      for (const test of spec.tests) {
        // Retries are off (playwright.config.ts), so a test has one result.
        const result = test.results.at(-1);
        if (!result || result.status !== "passed") notPassed.push(spec.title);
        for (const attachment of result?.attachments ?? [])
          if (attachment.name === "measurements.json" && attachment.body)
            measurements.push(
              ...z
                .array(measurementSchema)
                .parse(
                  JSON.parse(
                    Buffer.from(attachment.body, "base64").toString("utf8"),
                  ),
                ),
            );
      }
    for (const child of suite.suites ?? []) visit(child);
  };
  for (const suite of reportSchema.parse(report).suites) visit(suite);
  return { measurements, notPassed };
}

// ---------------------------------------------------------------------------------------------
// The acceptance rule declared on 2026-11-29

export type Side = "base" | "branch";

export type BudgetRun = {
  side: Side;
  /** 1-based position in the ABBA sequence (base, branch, branch, base, …). */
  order: number;
  measurements: Measurement[];
};

export const MIN_RUNS_PER_SIDE = 3;
/** A cap, so a mistyped input can't use the job's whole time limit and end unjudged. */
export const MAX_RUNS_PER_SIDE = 10;

/** Whether `runs` per commit is allowed: a whole number from 3 to 10. */
export const validRunsPerSide = (runs: number) =>
  Number.isInteger(runs) &&
  runs >= MIN_RUNS_PER_SIDE &&
  runs <= MAX_RUNS_PER_SIDE;

/**
 * The side that runs at `order` (1-based) in ABBA order: base, branch, branch, base,
 * base, branch, … Each pair swaps which side goes first, so a steady drift during the job
 * (caches, CPU boost or throttling, other tenants) affects both sides alike.
 */
export function abbaSide(order: number): Side {
  const pair = Math.ceil(order / 2);
  const firstInPair = order % 2 === 1;
  return (pair % 2 === 1) === firstInPair ? "base" : "branch";
}

/** Criterion 1: this measurement's branch median on CI within 5,000 ms. */
export const CRITERION_1 = {
  page: "/runs/{live}",
  what: "first tab visible (Timeline, all records read)",
  limitMs: 5_000,
} as const;

/** Criterion 2: worse only if the after-median exceeds the before-median by more than this. */
export function worseThresholdMs(beforeMedianMs: number): number {
  return Math.max(beforeMedianMs * 0.1, 100);
}

export function median(values: readonly number[]): number {
  if (values.length === 0) throw new Error("median of no values");
  const sorted = [...values].sort((a, b) => a - b);
  const middle = Math.floor(sorted.length / 2);
  return sorted.length % 2 === 1
    ? sorted[middle]
    : (sorted[middle - 1] + sorted[middle]) / 2;
}

export type Verdict =
  "met" | "missed" | "not worse" | "worse" | "not judged" | "incomplete";

export type ComparisonRow = {
  page: string;
  what: string;
  budgetMs: number | null;
  /** Each run's value in run order; null where a run has no such measurement. */
  baseMs: (number | null)[];
  branchMs: (number | null)[];
  baseMedianMs: number | null;
  branchMedianMs: number | null;
  /** Criterion 2's allowance over the base median, when judged by it. */
  thresholdMs: number | null;
  criterion: 1 | 2 | null;
  verdict: Verdict;
};

export type Comparison = {
  rows: ComparisonRow[];
  /** Why the evidence is incomplete; empty when it is complete. */
  problems: string[];
  criterion1: Verdict;
  criterion2: Verdict;
  /** Both criteria met on complete evidence. */
  accepted: boolean;
};

const keyOf = (m: { page: string; what: string }) => `${m.page} | ${m.what}`;

/**
 * Applies the declared rule to every run of one job: criterion 1 (the branch median of the
 * /runs/{live} first tab within 5,000 ms) and criterion 2 (no other budgeted measurement
 * worse, by medians, beyond max(10%, 100 ms)). Measurements without a budget are reported but
 * not judged. Missing or inconsistent evidence makes the result incomplete, never a pass.
 */
export function compareRuns(runs: readonly BudgetRun[]): Comparison {
  const problems: string[] = [];
  const bySide = (side: Side) =>
    runs.filter((run) => run.side === side).sort((a, b) => a.order - b.order);
  const base = bySide("base");
  const branch = bySide("branch");
  if (base.length !== branch.length)
    problems.push(
      `${base.length} base runs and ${branch.length} branch runs; the rule needs the same number`,
    );
  if (Math.min(base.length, branch.length) < MIN_RUNS_PER_SIDE)
    problems.push(`fewer than ${MIN_RUNS_PER_SIDE} runs per commit`);
  if (Math.max(base.length, branch.length) > MAX_RUNS_PER_SIDE)
    problems.push(`more than ${MAX_RUNS_PER_SIDE} runs per commit`);
  const orders = runs.map((run) => run.order).sort((a, b) => a - b);
  if (orders.some((order, i) => order !== i + 1))
    problems.push(`run orders are not 1 to ${runs.length} without gaps`);
  for (const run of runs)
    if (run.side !== abbaSide(run.order))
      problems.push(
        `run ${run.order} is ${run.side}, but ABBA order runs ${abbaSide(run.order)} there`,
      );

  const keys = new Map<string, { page: string; what: string }>();
  const budgets = new Map<string, Set<number | null>>();
  for (const run of [...base, ...branch]) {
    const seen = new Set<string>();
    for (const m of run.measurements) {
      const key = keyOf(m);
      if (seen.has(key))
        problems.push(`run ${run.order} (${run.side}) measured "${key}" twice`);
      seen.add(key);
      if (!keys.has(key)) keys.set(key, { page: m.page, what: m.what });
      budgets.set(key, (budgets.get(key) ?? new Set()).add(m.budgetMs));
    }
  }
  if (!keys.has(keyOf(CRITERION_1)))
    problems.push(`no run measured "${keyOf(CRITERION_1)}"`);

  const valuesFor = (side: BudgetRun[], key: string) =>
    side.map(
      (run) => run.measurements.find((m) => keyOf(m) === key)?.ms ?? null,
    );

  const rows = [...keys.entries()].map(
    ([key, { page, what }]): ComparisonRow => {
      const budgetSet = budgets.get(key) ?? new Set();
      if (budgetSet.size > 1)
        problems.push(`"${key}" has different budgets in different runs`);
      const budgetMs = [...budgetSet][0] ?? null;
      const baseMs = valuesFor(base, key);
      const branchMs = valuesFor(branch, key);
      const complete =
        base.length > 0 &&
        branch.length > 0 &&
        [...baseMs, ...branchMs].every((ms) => ms !== null);
      if (!complete) problems.push(`"${key}" is missing from at least one run`);
      const present = (values: (number | null)[]) =>
        values.filter((ms): ms is number => ms !== null);
      const baseMedianMs = present(baseMs).length
        ? median(present(baseMs))
        : null;
      const branchMedianMs = present(branchMs).length
        ? median(present(branchMs))
        : null;
      const row = {
        page,
        what,
        budgetMs,
        baseMs,
        branchMs,
        baseMedianMs,
        branchMedianMs,
      };
      if (key === keyOf(CRITERION_1))
        return {
          ...row,
          thresholdMs: null,
          criterion: 1,
          verdict:
            !complete || branchMedianMs === null
              ? "incomplete"
              : branchMedianMs <= CRITERION_1.limitMs
                ? "met"
                : "missed",
        };
      if (budgetMs === null)
        return {
          ...row,
          thresholdMs: null,
          criterion: null,
          verdict: "not judged",
        };
      if (!complete || baseMedianMs === null || branchMedianMs === null)
        return {
          ...row,
          thresholdMs: null,
          criterion: 2,
          verdict: "incomplete",
        };
      const thresholdMs = worseThresholdMs(baseMedianMs);
      return {
        ...row,
        thresholdMs,
        criterion: 2,
        verdict:
          branchMedianMs > baseMedianMs + thresholdMs ? "worse" : "not worse",
      };
    },
  );

  const evidenceComplete = problems.length === 0;
  const criterion1Row = rows.find((row) => row.criterion === 1);
  const criterion1: Verdict =
    !evidenceComplete || !criterion1Row ? "incomplete" : criterion1Row.verdict;
  const judged = rows.filter((row) => row.criterion === 2);
  const criterion2: Verdict = !evidenceComplete
    ? "incomplete"
    : judged.some((row) => row.verdict === "worse")
      ? "worse"
      : "not worse";
  return {
    rows,
    problems,
    criterion1,
    criterion2,
    accepted: criterion1 === "met" && criterion2 === "not worse",
  };
}

// ---------------------------------------------------------------------------------------------
// The job summary

/** The runner and commits, recorded with every job's results. */
export const runnerInfoSchema = z.object({
  cpuModel: z.string(),
  logicalCpus: z.number().int().positive(),
  os: z.string(),
  node: z.string(),
  baseSha: z.string(),
  branchSha: z.string(),
  runsPerCommit: z.number().int().positive(),
});
export type RunnerInfo = z.infer<typeof runnerInfoSchema>;

const ms = (value: number | null) =>
  value === null ? "—" : `${Math.round(value).toLocaleString("en-US")}`;

/** Markdown for the job summary: the runner, the verdicts, and every run's values. */
export function renderSummary(
  runner: RunnerInfo,
  comparison: Comparison,
  notPassed: { side: Side; order: number; title: string }[],
): string {
  const lines = [
    "## Large-run budgets: merge base vs branch",
    "",
    `- Runner: ${runner.cpuModel}, ${runner.logicalCpus} logical CPUs, ${runner.os}, Node ${runner.node}`,
    `- Base (merge base): \`${runner.baseSha}\``,
    `- Branch: \`${runner.branchSha}\``,
    `- ${runner.runsPerCommit} runs per commit, in ABBA order: base, branch, branch, base, …`,
    "",
    `**Criterion 1** (\`${CRITERION_1.page}\` ${CRITERION_1.what}, branch median ≤ ${CRITERION_1.limitMs.toLocaleString("en-US")} ms): ${comparison.criterion1}`,
    "",
    `**Criterion 2** (no other budgeted measurement worse: branch median > base median + max(10%, 100 ms)): ${comparison.criterion2}`,
    "",
  ];
  if (comparison.problems.length > 0)
    lines.push(
      "**Evidence incomplete:**",
      ...comparison.problems.map((problem) => `- ${problem}`),
      "",
    );
  lines.push(
    "| Page | Measurement | Budget (ms) | Base runs (ms) | Base median | Branch runs (ms) | Branch median | Allowance | Verdict |",
    "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ...comparison.rows.map(
      (row) =>
        `| \`${row.page}\` | ${row.what} | ${ms(row.budgetMs)} | ${row.baseMs.map(ms).join(", ")} | ${ms(row.baseMedianMs)} | ${row.branchMs.map(ms).join(", ")} | ${ms(row.branchMedianMs)} | ${ms(row.thresholdMs)} | ${row.verdict} |`,
    ),
    "",
    "Measurements without a budget are reported, not judged. A test that missed a budget is reported as not passed; its measurements still count.",
  );
  if (notPassed.length > 0)
    lines.push(
      "",
      "**Tests not passed:**",
      ...notPassed.map(
        ({ side, order, title }) => `- run ${order} (${side}): ${title}`,
      ),
    );
  return `${lines.join("\n")}\n`;
}
