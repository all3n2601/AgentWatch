import assert from "node:assert/strict";
import test from "node:test";
import { analysisIdentifier, createAnalysisApi } from "../lib/run-analysis-api";
import {
  loadRunPaths,
  loadSlowRuns,
  runPathsQuery,
} from "../lib/run-analysis-load";
import {
  pathReportSchema,
  slowRunReportSchema,
} from "../lib/run-analysis-schema";
import {
  extraPartRows,
  modelQueueEstimateText,
  noComparisonText,
  pathCaveats,
  pathFootnote,
  pathLead,
  pathRows,
  pathsDigest,
  percentText,
  secondsInWords,
  serverChoiceLabel,
  slowRuleText,
  slowRunRows,
  slowRunsCoverage,
  slowRunsDigest,
  slowRunsSummary,
  smallGroupsText,
  stepIdTitle,
  stepTitle,
  taskChoiceLabel,
} from "../lib/run-analysis-view";
import {
  pathReport,
  SECOND_SLOW_RUN_ID,
  SLOW_RUN_ID,
  slowRun,
  slowRunReport,
} from "./analysis-fixtures";

const URL_BASE = "http://worker.test/v1/live/analysis";

test("durations and shares are written in words, and a tiny share is never 0%", () => {
  assert.equal(secondsInWords(0), "0 seconds");
  assert.equal(secondsInWords(1), "1 second");
  assert.equal(secondsInWords(0.25), "0.25 seconds");
  assert.equal(secondsInWords(58.93), "58.9 seconds");
  assert.equal(secondsInWords(3336.8), "3,337 seconds");
  assert.equal(secondsInWords(0.004), "less than 0.01 seconds");
  assert.equal(percentText(0.928), "93%");
  assert.equal(percentText(0.001), "less than 1%");
  assert.equal(percentText(0), "0%");
});

test("the declared rule is said in words from the worker's constants", () => {
  assert.equal(
    slowRuleText({ percentile: 0.95, median_multiple: 2, min_group_runs: 20 }),
    "Unusually slow means slower than 95% of the completed runs of the same task, on the same model server with the same limit setting, and more than twice their typical (median) time. Completed and failed runs are judged against them; cancelled runs are left out, so a quick failure or a cancellation never lowers the typical time. Tasks with fewer than 20 completed runs are not judged.",
  );
});

test("the lead names how many runs were slow and the largest share of their extra time", () => {
  const summary = slowRunsSummary(slowRunReport());
  assert.equal(summary.kind, "slow");
  assert.equal(
    summary.lead,
    "2 runs were unusually slow; 89% of the 13.5 seconds of extra time the slower parts added was the model working longer.",
  );
  if (summary.kind !== "slow") return;
  assert.deepEqual(
    summary.segments.map((segment) => [segment.id, segment.family]),
    [
      ["queue", "wait"],
      ["model", "work"],
    ],
  );
  assert.match(
    summary.barDescription,
    /^Where the 13\.5 seconds of extra time the slower parts added went: waiting for a runner slot 1\.5 seconds \(11%\), model working 12\.0 seconds \(89%\)\.$/,
  );
  // Tools were quicker in total, so they are said in words instead of dropped.
  assert.equal(summary.quicker, "tools was 0.30 seconds quicker than typical");
});

test("a part quicker than typical never pushes a drawn share past 100%", () => {
  // Net extra 4 s: the model added 10 s and tools saved 6 s. Dividing by the net would say
  // "250% of their 4.0 seconds"; every share is of the 10 s the slower part added instead.
  const report = slowRunReport({
    extra_seconds: 4,
    extra_by_part: [
      { part: "queue", extra_seconds: 0 },
      { part: "model", extra_seconds: 10 },
      { part: "tools", extra_seconds: -6 },
      { part: "retrieval", extra_seconds: 0 },
      { part: "other", extra_seconds: 0 },
    ],
  });
  const summary = slowRunsSummary(report);
  assert.equal(
    summary.lead,
    "2 runs were unusually slow; 100% of the 10.0 seconds of extra time the slower parts added was the model working longer.",
  );
  if (summary.kind !== "slow") return;
  assert.equal(summary.quicker, "tools was 6.0 seconds quicker than typical");
  assert.deepEqual(
    extraPartRows(report).map((row) => [row.id, row.share]),
    [["model", 1]],
  );
  assert.equal(
    slowRunsDigest(report).detail,
    "100% of the 10.0 seconds of extra time the slower parts added was the model working longer.",
  );
});

test("no runs, too few runs and no slow run each lead with their own sentence", () => {
  const empty = slowRunReport({
    analysed_runs: 0,
    judged_runs: 0,
    slow_run_count: 0,
    runs: [],
  });
  assert.equal(slowRunsSummary(empty).kind, "no-runs");
  const tooFew = slowRunsSummary(
    slowRunReport({ judged_runs: 0, slow_run_count: 0, runs: [] }),
  );
  assert.equal(tooFew.kind, "too-few");
  assert.match(tooFew.lead, /at least 20 timed completed runs/);
  const none = slowRunsSummary(slowRunReport({ slow_run_count: 0, runs: [] }));
  assert.equal(
    none.lead,
    "None of the 65 runs judged was unusually slow for its task.",
  );
});

test("each slow run row heads with its run time, its extra and how many times normal", () => {
  const [first, second] = slowRunRows(slowRunReport());
  assert.equal(first.runId, SLOW_RUN_ID);
  assert.equal(first.taskId, "fix-slug-case");
  // The task is the title, so the meta line does not repeat it.
  assert.deepEqual(first.meta, [
    "ollama",
    "no limit set",
    "completed",
    "2026-11-15",
  ]);
  assert.equal(first.runText, "10.5 seconds");
  assert.equal(first.headlineDetail, "9.0 seconds extra · 7× normal");
  // The whole split in one sentence, for assistive technology.
  assert.equal(
    first.lead,
    "Took 10.5 seconds: a normal run of this task takes 1.5 seconds, so 9.0 seconds were extra (about 7 times normal).",
  );
  assert.equal(first.normalLabel, "normal 1.5 seconds");
  assert.equal(first.extraLabel, "extra 9.0 seconds");
  assert.equal(second.runId, SECOND_SLOW_RUN_ID);
  assert.equal(second.headlineDetail, "4.2 seconds extra · 3.8× normal");
  assert.deepEqual(second.meta.slice(0, 2), [
    "vllm",
    "limit setting not recorded",
  ]);
});

test("a slow run's multiple is whole above ten times, and a near-zero normal run gives none", () => {
  const [far] = slowRunRows(
    slowRunReport({
      runs: [slowRun(SLOW_RUN_ID, { model: [60.6, 1.7] })],
    }),
  );
  assert.equal(far.headlineDetail, "58.9 seconds extra · 36× normal");
  const [instant] = slowRunRows(
    slowRunReport({ runs: [slowRun(SLOW_RUN_ID, { model: [3, 0] })] }),
  );
  assert.equal(instant.headlineDetail, "3.0 seconds extra");
  assert.equal(
    instant.lead,
    "Took 3.0 seconds: a normal run of this task takes 0 seconds, so 3.0 seconds were extra.",
  );
});

test("each slow run is one bar on a shared scale that adds up to its run time", () => {
  const [first, second] = slowRunRows(slowRunReport());
  // The slowest listed run fills the width; everything else is to that scale.
  assert.equal(first.runScale, 1);
  assert.equal(second.runScale, 5.7 / 10.5);
  // No part was quicker: the outlined part is exactly the normal run.
  assert.deepEqual(
    first.segments.map((segment) => [segment.id, segment.seconds]),
    [
      ["typical", 1.5],
      ["queue", 1],
      ["model", 8],
    ],
  );
  // Tools saved 0.30 seconds, so the outlined part is 1.2 seconds, not 1.5: the bar is never
  // drawn longer than the run was, and the saving is said in the row's details.
  const [start, ...extra] = second.segments;
  assert.equal(start.id, "typical");
  assert.ok(Math.abs(start.seconds - 1.2) < 1e-9);
  assert.deepEqual(
    extra.map((segment) => [segment.id, segment.seconds]),
    [
      ["queue", 0.5],
      ["model", 4],
    ],
  );
  const total = second.segments.reduce(
    (sum, segment) => sum + segment.share,
    0,
  );
  assert.ok(Math.abs(total - 1) < 1e-9);
  assert.ok(
    second.details.includes(
      "Tools was 0.30 seconds quicker than normal, so the outlined part is 0.30 seconds shorter than a normal run and the coloured parts add up to 0.30 seconds more than the extra.",
    ),
  );
});

test("the vLLM estimate is labelled as shared and absent when no slow run has one", () => {
  const text = modelQueueEstimateText(slowRunReport());
  assert.match(
    text ?? "",
    /^Estimate, shared by overlapping runs: for the 1 slow run on vLLM, about 1\.5 seconds/,
  );
  assert.match(text ?? "", /not added to it/);
  assert.equal(
    modelQueueEstimateText(slowRunReport({ estimated_model_queue: null })),
    null,
  );
});

test("untimed runs, cut history and small groups are reported, never counted as zero", () => {
  assert.deepEqual(slowRunsCoverage(slowRunReport({ truncated: true })), [
    "1 run could not be timed from their step ticks and is left out, not counted as zero: 1 without one top-level step with a start and a finish.",
    "Only the newest 10,000 completed and failed runs were read; older runs are not judged.",
  ]);
  assert.equal(
    smallGroupsText(slowRunReport()),
    "Not enough completed runs of these tasks to judge: fix-retry-delay, on ollama, no limit set (4 runs, 3 completed).",
  );
  assert.equal(
    smallGroupsText(slowRunReport({ small_groups: [], small_group_runs: 0 })),
    null,
  );
  // A group whose runs all completed names them once.
  const completedOnly = slowRunReport();
  assert.equal(
    smallGroupsText({
      ...completedOnly,
      small_groups: completedOnly.small_groups.map((group) => ({
        ...group,
        baseline_runs: group.runs,
      })),
    }),
    "Not enough completed runs of these tasks to judge: fix-retry-delay, on ollama, no limit set (4 completed runs).",
  );
});

test("step names are plain words and reads are numbered, never named after a file", () => {
  assert.equal(stepTitle({ name: "read_file", occurrence: 2 }), "Read file 2");
  assert.equal(
    stepTitle({ name: "apply_patch", occurrence: 2 }),
    "Write another fix",
  );
  assert.equal(
    stepTitle({ name: "custom_tool", occurrence: 3 }),
    "Step “custom_tool” (3rd time)",
  );
  assert.equal(stepIdTitle("tool-4-run_tests"), "Run the tests (step 4)");
  assert.equal(stepIdTitle("model-call-5"), "Model call 5");
});

test("aligned rows put skipped steps on their own row with the difference in words", () => {
  const comparison = pathReport().comparison!;
  const rows = pathRows(comparison);
  assert.deepEqual(
    rows.map((row) => [
      row.passed?.title ?? "(skipped)",
      row.failed?.title ?? "(skipped)",
    ]),
    [
      ["Search the docs", "Search the docs"],
      ["Read file 1", "Read file 1"],
      ["Read file 2", "(skipped)"],
      ["Write a fix", "Write a fix"],
      ["(skipped)", "Write another fix"],
    ],
  );
  assert.equal(
    rows[2].difference,
    "The difference: failed runs never read file 2",
  );
  assert.equal(
    rows[4].difference,
    "The difference: only failed runs wrote another fix, and that step failed",
  );
  assert.equal(rows[4].failed?.failed, true);
  assert.equal(rows[0].difference, null);
  assert.equal(
    rows[2].description,
    "Step 3. Passed runs: Read file 2. Failed runs: skipped. The difference: failed runs never read file 2.",
  );
});

test("the paths lead, footnote and caveats use the real counts and say what is not proven", () => {
  const comparison = pathReport().comparison!;
  assert.equal(
    pathLead(comparison),
    "On fix-window-count, 12 runs passed and 5 failed. Compared with the most common passed path, the most common failed path (4 runs) skipped “Read file 2” and added “Write another fix”, which failed.",
  );
  assert.equal(
    pathFootnote(comparison),
    "Not drawn: 2 passed runs took another path (2 runs); 1 failed run took another path (1 run).",
  );
  const caveats = pathCaveats(comparison);
  assert.match(
    caveats[0],
    /^This is an observed difference, not a proven cause: .*passed runs used ollama and failed runs vllm/,
  );
  assert.equal(
    caveats[1],
    "Passed runs were registered on 2026-11-05, failed runs from 2026-11-11 to 2026-11-26.",
  );
  assert.match(caveats[2], /which file each read opened is not known/);
  assert.match(caveats[3], /^“Passed” means the run ended completed/);
  const same = pathLead({ ...comparison, difference_rows: [] });
  assert.match(
    same,
    /took the same steps, so the steps do not explain the outcome\.$/,
  );
});

test("responses are validated: rows past a path's end and non-finite numbers are refused", () => {
  assert.equal(slowRunReportSchema.safeParse(slowRunReport()).success, true);
  assert.equal(pathReportSchema.safeParse(pathReport()).success, true);
  const report = pathReport();
  const broken = {
    ...report,
    comparison: { ...report.comparison!, rows: [{ passed: 9, failed: null }] },
  };
  assert.equal(pathReportSchema.safeParse(broken).success, false);
  const bad = { ...slowRunReport(), extra_seconds: Number.NaN };
  assert.equal(slowRunReportSchema.safeParse(bad).success, false);
  const run = slowRun(SLOW_RUN_ID, {}, { run_id: "not-a-uuid" });
  assert.equal(
    slowRunReportSchema.safeParse(slowRunReport({ runs: [run] })).success,
    false,
  );
});

test("the client sends the scope and parameters, and a failure is an unavailable load", async () => {
  const requested: string[] = [];
  const fetchImpl = (async (input: RequestInfo | URL) => {
    requested.push(String(input));
    return String(input).includes("slow-runs")
      ? Response.json({ detail: "Database unavailable" }, { status: 503 })
      : Response.json(pathReport());
  }) as typeof fetch;
  const api = createAnalysisApi(URL_BASE, {
    fetchImpl,
    enterprise: "unassigned",
  });
  assert.deepEqual(await loadSlowRuns(api), {
    kind: "unavailable",
    message: "The live API responded with HTTP 503.",
  });
  const paths = await loadRunPaths(api, { task: "fix window", server: "vllm" });
  assert.equal(paths.kind, "ready");
  assert.deepEqual(requested, [
    `${URL_BASE}/slow-runs?enterprise=unassigned`,
    `${URL_BASE}/paths?task=fix+window&model_server=vllm&enterprise=unassigned`,
  ]);
});

test("without a task the comparable task with the most failed runs is read", async () => {
  const requested: string[] = [];
  const fetchImpl = (async (input: RequestInfo | URL) => {
    requested.push(String(input));
    return Response.json(
      String(input).includes("task=")
        ? pathReport()
        : pathReport({
            task_id: null,
            comparable: false,
            comparison: null,
            server_outcomes: [],
          }),
    );
  }) as typeof fetch;
  const load = await loadRunPaths(createAnalysisApi(URL_BASE, { fetchImpl }), {
    server: "vllm",
  });
  assert.equal(load.kind, "ready");
  if (load.kind !== "ready") return;
  assert.deepEqual(
    load.comparableTasks.map((task) => task.task_id),
    ["fix-window-count", "fix-config"],
  );
  // A server without a task is dropped: it only narrows a chosen task.
  assert.deepEqual(requested, [
    `${URL_BASE}/paths`,
    `${URL_BASE}/paths?task=fix-window-count`,
  ]);
});

test("a scope with no comparable task makes one read and has nothing to compare", async () => {
  let reads = 0;
  const fetchImpl = (async () => {
    reads += 1;
    return Response.json(
      pathReport({
        tasks: [{ task_id: "a", passed: 3, failed: 0 }],
        task_id: null,
        comparison: null,
        comparable: false,
      }),
    );
  }) as typeof fetch;
  const load = await loadRunPaths(
    createAnalysisApi(URL_BASE, { fetchImpl }),
    {},
  );
  assert.equal(reads, 1);
  assert.equal(load.kind === "ready" && load.comparableTasks.length, 0);
});

test("a thrown read is an unavailable load, never an empty one", async () => {
  const fetchImpl = (async () => {
    throw new Error("socket closed");
  }) as typeof fetch;
  const load = await loadSlowRuns(createAnalysisApi(URL_BASE, { fetchImpl }));
  assert.equal(load.kind, "unavailable");
});

test("only one plain, acceptable task or server value is passed on", () => {
  assert.deepEqual(runPathsQuery({ task: "fix-a", server: "vllm" }), {
    task: "fix-a",
    server: "vllm",
  });
  assert.deepEqual(runPathsQuery({ task: ["a", "b"], server: " " }), {
    task: undefined,
    server: undefined,
  });
  assert.equal(analysisIdentifier("x".repeat(129)), undefined);
  assert.equal(analysisIdentifier("a\u0000b"), undefined);
});

test("the extra time chart is largest first, shares the lead's denominator and highlights one part", () => {
  const rows = extraPartRows(slowRunReport());
  // Tools saved time in total, so they are not drawn (the quicker line says so).
  assert.deepEqual(
    rows.map((row) => [row.id, row.seconds, row.largest]),
    [
      ["model", 12, true],
      ["queue", 1.5, false],
    ],
  );
  // 12 of the 13.5 seconds the drawn parts added: the same 89% as the lead sentence and the
  // chart's accessible name. Not 12 of the 13.2 net seconds, which the 0.3 seconds tools saved
  // reduce: that would give the drawn parts 102% between them.
  assert.equal(percentText(rows[0].share), "89%");
  assert.equal(percentText(rows[1].share), "11%");
  assert.equal(rows[0].share + rows[1].share, 1);
  assert.equal(rows[0].length, 1);
  assert.equal(rows[1].length, 1.5 / 12);
  // With no net extra time there is no share to give, never a made-up 0%.
  const none = extraPartRows(
    slowRunReport({
      extra_seconds: 0,
      extra_by_part: [{ part: "model", extra_seconds: 1 }],
    }),
  );
  assert.deepEqual(none, []);
});

test("each slow run's key is largest first, and parts under 1% of the extra are added up", () => {
  const [first, second] = slowRunRows(slowRunReport());
  assert.deepEqual(first.keyParts, [
    { id: "model", label: "Model working", seconds: "8.0 seconds" },
    { id: "queue", label: "Waiting for a runner slot", seconds: "1 second" },
  ]);
  assert.equal(first.smallerParts, null);
  assert.equal(
    first.extraLine,
    "The extra 9.0 seconds were: model working 8.0 seconds, waiting for a runner slot 1 second.",
  );
  // A part that was quicker than normal is left out of the key and said in the details.
  assert.doesNotMatch(second.extraLine, /tools/);
  assert.ok(second.keyParts.every((part) => part.id !== "tools"));
  // Tools added 0.05 of 9.05 extra seconds: under 1%, so the key adds it into "other parts",
  // while the exact line still names it.
  const [small] = slowRunRows(
    slowRunReport({
      runs: [slowRun(SLOW_RUN_ID, { model: [10, 1], tools: [0.05, 0] })],
    }),
  );
  assert.deepEqual(
    small.keyParts.map((part) => part.id),
    ["model"],
  );
  assert.deepEqual(small.smallerParts, {
    ids: ["tools"],
    seconds: "0.05 seconds",
  });
  assert.match(small.extraLine, /tools 0\.05 seconds\.$/);
});

test("the slowest step, quicker parts and the vLLM estimate are kept as quieter details", () => {
  const [first, second] = slowRunRows(slowRunReport());
  assert.deepEqual(first.details, [
    "Slowest step: Model call 1, 9.0 seconds (normal 1 second).",
  ]);
  assert.equal(second.details.length, 3);
  assert.match(second.details[1], /^Tools was 0\.30 seconds quicker/);
  assert.match(
    second.details[2],
    /^Estimate, shared by overlapping runs: about 2\.0 seconds of its model time may have been waiting in vLLM's queue \(normal 0\.50 seconds\)\.$/,
  );
});

test("the page summary answers each analysis with its real numbers or says why it cannot", () => {
  assert.deepEqual(slowRunsDigest(slowRunReport()), {
    headline: "2 of 65 runs judged were unusually slow",
    detail:
      "89% of the 13.5 seconds of extra time the slower parts added was the model working longer.",
    charted: true,
  });
  const empty = slowRunsDigest(
    slowRunReport({
      analysed_runs: 0,
      judged_runs: 0,
      slow_run_count: 0,
      runs: [],
    }),
  );
  assert.equal(empty.headline, "Nothing to judge yet");
  assert.equal(empty.charted, false);
  assert.equal(
    slowRunsDigest(slowRunReport({ judged_runs: 0, slow_run_count: 0 }))
      .headline,
    "Not judged yet",
  );
  assert.equal(
    slowRunsDigest(slowRunReport({ slow_run_count: 0, runs: [] })).detail,
    "None of the 65 runs judged was unusually slow for its task.",
  );

  assert.deepEqual(pathsDigest(pathReport(), 2), {
    headline: "5 of 17 runs of fix-window-count failed",
    detail:
      "Compared with the most common passed path, the most common failed path skipped “Read file 2” and added “Write another fix”, which failed.",
    charted: true,
  });
  assert.equal(pathsDigest(pathReport(), 0).headline, "Nothing to compare yet");
  const narrowed = pathsDigest(
    pathReport({ model_server: "vllm", comparison: null }),
    2,
  );
  assert.equal(narrowed.charted, false);
  assert.equal(
    narrowed.detail,
    "Nothing to compare for fix-window-count on vllm: it needs at least one passed and one failed run.",
  );
  assert.equal(
    noComparisonText(null, null),
    "Choose a task to compare its passed and failed runs.",
  );
});

test("menu choices name each task and model server with its passed and failed counts", () => {
  assert.equal(
    taskChoiceLabel({ task_id: "fix-a", passed: 1364, failed: 73 }),
    "fix-a: 1,364 passed, 73 failed",
  );
  assert.equal(
    serverChoiceLabel({ model_server: "vllm", passed: 9, failed: 0 }),
    "Only vllm: 9 passed, 0 failed",
  );
});
