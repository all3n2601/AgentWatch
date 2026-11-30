import {
  appendFileSync,
  existsSync,
  readdirSync,
  readFileSync,
  writeFileSync,
} from "node:fs";
import os from "node:os";
import path from "node:path";
import {
  compareRuns,
  differingBudgetInputs,
  measurementsFromReport,
  MAX_RUNS_PER_SIDE,
  MIN_RUNS_PER_SIDE,
  renderSummary,
  runnerInfoSchema,
  validRunsPerSide,
  type BudgetRun,
  type Side,
} from "./budget-report";

// Command-line steps of the CI budget job (.github/workflows/budgets.yaml); the logic is in
// budget-report.ts. The job runs the merge base's copy, from the base checkout's apps/web, so
// the branch under test never runs its own judge; inputs-identical also refuses a branch whose
// copy differs. Run with `node --import tsx e2e/budget-ci.ts <command>`:
//   inputs-identical <base apps/web> <branch apps/web>
//   runner-info <results dir> <base sha> <branch sha> <runs per commit>
//   report <results dir>
// Each run's Playwright JSON report is read from <results dir>/runs/<NN>-<base|branch>/report.json.

const readFrom = (root: string) => (file: string) => {
  const target = path.join(root, file);
  try {
    return readFileSync(target, "utf8");
  } catch {
    return null;
  }
};

function inputsIdentical(baseRoot: string, branchRoot: string) {
  const problems = differingBudgetInputs(
    readFrom(baseRoot),
    readFrom(branchRoot),
  );
  if (problems.length > 0) {
    console.error(
      "The budget spec or fixtures differ between the merge base and the branch, so their timings would not be comparable:",
    );
    for (const problem of problems) console.error(`- ${problem}`);
    process.exit(1);
  }
  console.log("The budget spec and fixtures are identical in both commits.");
}

function runnerInfo(
  out: string,
  baseSha: string,
  branchSha: string,
  runs: string,
) {
  const runsPerCommit = Number(runs);
  if (!validRunsPerSide(runsPerCommit)) {
    console.error(
      `runs must be a whole number from ${MIN_RUNS_PER_SIDE} to ${MAX_RUNS_PER_SIDE}; got ${runs}`,
    );
    process.exit(1);
  }
  const cpus = os.cpus();
  const info = runnerInfoSchema.parse({
    cpuModel: cpus[0]?.model.trim() || "unknown",
    logicalCpus: cpus.length,
    os: `${os.type()} ${os.release()} ${os.arch()}`,
    node: process.version,
    baseSha,
    branchSha,
    runsPerCommit,
  });
  writeFileSync(
    path.join(out, "runner.json"),
    `${JSON.stringify(info, null, 2)}\n`,
  );
  console.log(JSON.stringify(info, null, 2));
}

const RUN_DIRECTORY = /^(\d+)-(base|branch)$/;

function report(out: string) {
  const runner = runnerInfoSchema.parse(
    JSON.parse(readFileSync(path.join(out, "runner.json"), "utf8")),
  );
  const runs: BudgetRun[] = [];
  const notPassed: { side: Side; order: number; title: string }[] = [];
  const unreadable: string[] = [];
  for (const name of readdirSync(path.join(out, "runs")).sort()) {
    const match = RUN_DIRECTORY.exec(name);
    if (!match) continue;
    const order = Number(match[1]);
    const side = match[2] === "base" ? "base" : "branch";
    const reportFile = path.join(out, "runs", name, "report.json");
    if (!existsSync(reportFile)) {
      // The run left no report (it crashed before Playwright wrote one): no measurements.
      unreadable.push(`run ${order} (${side}) has no report.json`);
      runs.push({ side, order, measurements: [] });
      continue;
    }
    const parsed = measurementsFromReport(
      JSON.parse(readFileSync(reportFile, "utf8")),
    );
    runs.push({ side, order, measurements: parsed.measurements });
    for (const title of parsed.notPassed)
      notPassed.push({ side, order, title });
  }
  const comparison = compareRuns(runs);
  comparison.problems.unshift(...unreadable);
  const summary = renderSummary(runner, comparison, notPassed);
  writeFileSync(
    path.join(out, "measurements.json"),
    `${JSON.stringify({ runner, runs, comparison }, null, 2)}\n`,
  );
  writeFileSync(path.join(out, "summary.md"), summary);
  if (process.env.GITHUB_STEP_SUMMARY)
    appendFileSync(process.env.GITHUB_STEP_SUMMARY, summary);
  console.log(summary);
  if (comparison.problems.length > 0 || !comparison.accepted) process.exit(1);
}

const [command, ...args] = process.argv.slice(2);
if (command === "inputs-identical" && args.length === 2)
  inputsIdentical(args[0], args[1]);
else if (command === "runner-info" && args.length === 4)
  runnerInfo(args[0], args[1], args[2], args[3]);
else if (command === "report" && args.length === 1) report(args[0]);
else {
  console.error(
    "usage: budget-ci.ts inputs-identical <base> <branch> | runner-info <out> <base sha> <branch sha> <runs> | report <out>",
  );
  process.exit(2);
}
