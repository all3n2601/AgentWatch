import assert from "node:assert/strict";
import test from "node:test";
import { runPageSchema, runSnapshotSchema } from "../lib/live-api-schema";
import type { LiveRunPage, LiveRunSnapshot } from "../lib/live-api-schema";
import {
  alignLiveSteps,
  buildLiveComparePage,
  buildLiveComparison,
  compareLiveConfiguration,
  liveMetricDeltas,
  type LiveSnapshotRead,
} from "../lib/live-compare";
import {
  loadLiveComparePageWith,
  type LiveCompareApi,
} from "../lib/live-compare-load-core";

// Synthetic live runs for tests only; they are not recorded-run evidence.
const RUN_A = "11111111-1111-4111-8111-111111111111";
const RUN_B = "22222222-2222-4222-8222-222222222222";
const RUN_C = "33333333-3333-4333-8333-333333333333";
const OBSERVED = "2026-12-08T14:32:01.000Z";

type StepSpec = {
  id: string;
  /** queue, execution, cpu seconds; null models an unfinished step. */
  timing: { queue: number; execution: number; cpu: number | null } | null;
  parent?: string;
};

function snapshot(
  runId: string,
  {
    model = "qwen3:1.7b" as string | null,
    task = "sdk-example-v1",
    digest = "digest-0123456789abcdef",
    state = "completed",
    steps = [
      { id: "sum", timing: { queue: 1, execution: 3, cpu: 2 } },
    ] as StepSpec[],
  } = {},
): LiveRunSnapshot {
  return runSnapshotSchema.parse({
    run_id: runId,
    registration: {
      contract_version: "live-contracts-v1",
      request_id: "req",
      task_id: task,
      configuration_digest: digest,
      clock_ids: ["clock"],
      resources: [],
      model,
    },
    state,
    revision: 1,
    cleanup_requested: false,
    created_at: OBSERVED,
    updated_at: OBSERVED,
    sequence: 1,
    request_id: "req",
    reason: null,
    cleanup_confirmed: null,
    unfinished_steps: steps.filter((s) => s.timing === null).map((s) => s.id),
    steps: steps.map((spec, index) => ({
      event: {
        contract_version: "live-contracts-v1",
        record_type: "step_event",
        run_id: runId,
        task_id: task,
        observed_at: OBSERVED,
        clock_id: "clock",
        event_id: `event-${index}`,
        step_id: spec.id,
        step_type: "other",
        parent_step_id: spec.parent ?? null,
        trace_id: "trace",
        span_id: `span-${index}`,
        resource_id: null,
        service_id: null,
        sequence: index,
        state: spec.timing ? "completed" : "running",
        submitted_tick_ns: 0,
        started_tick_ns: spec.timing ? 1 : null,
        finished_tick_ns: spec.timing ? 2 : null,
        cpu_seconds: spec.timing?.cpu ?? null,
        cpu_scope: spec.timing?.cpu == null ? null : "process",
        reason: null,
      },
      timings: spec.timing
        ? {
            queue_seconds: spec.timing.queue,
            execution_seconds: spec.timing.execution,
            duration_seconds: spec.timing.queue + spec.timing.execution,
            cpu_seconds: spec.timing.cpu,
            queue_fraction:
              spec.timing.queue / (spec.timing.queue + spec.timing.execution),
          }
        : {
            queue_seconds: null,
            execution_seconds: null,
            duration_seconds: null,
            cpu_seconds: null,
            queue_fraction: null,
          },
    })),
    changes: [],
    gaps: [],
    records: [],
    next_cursor: null,
  });
}

const ready = (run: LiveRunSnapshot): LiveSnapshotRead => ({
  status: "ready",
  snapshot: run,
});

const headers = (...runs: LiveRunSnapshot[]): LiveRunPage["runs"] =>
  runPageSchema.parse({
    runs: runs.map(({ steps, changes, gaps, records, ...header }) => header),
    next_cursor: null,
  }).runs;

test("matching live runs show candidate minus baseline for every timing", () => {
  const baseline = snapshot(RUN_A, {
    steps: [{ id: "sum", timing: { queue: 1, execution: 3, cpu: 2 } }],
  });
  const candidate = snapshot(RUN_B, {
    steps: [{ id: "sum", timing: { queue: 3, execution: 5, cpu: 4 } }],
  });
  const comparison = buildLiveComparison(baseline, candidate);
  assert.equal(comparison.compatibility.verdict, "match");
  assert.equal(comparison.differencesShown, true);
  const byId = Object.fromEntries(comparison.metrics.map((m) => [m.id, m]));
  assert.equal(byId.total.deltaSeconds, 4);
  assert.equal(byId.total.ratio, 2);
  assert.equal(byId.queue.deltaSeconds, 2);
  assert.equal(byId.execution.deltaSeconds, 2);
  assert.equal(byId.cpu.deltaSeconds, 2);
  assert.match(comparison.headline?.title ?? "", /^Total step time \+/);
  assert.match(comparison.interpretation, /not causal/);
  assert.equal(comparison.candidate.kind, "live");
  assert.equal(comparison.candidate.evidenceHref, null);
});

test("a differing model label withholds every difference", () => {
  const baseline = snapshot(RUN_A, { model: "qwen3:1.7b" });
  const candidate = snapshot(RUN_B, { model: "llama3.2:3b" });
  const comparison = buildLiveComparison(baseline, candidate);
  assert.equal(comparison.compatibility.verdict, "differs");
  assert.deepEqual(comparison.compatibility.differing, ["Model label"]);
  assert.equal(comparison.differencesShown, false);
  assert.ok(comparison.metrics.every((m) => m.deltaSeconds === null));
  assert.ok(comparison.steps.every((s) => s.duration.deltaSeconds === null));
  assert.equal(comparison.headline, null);
  assert.deepEqual(comparison.largestStepDifferences, []);
  // Each run's own value stays visible.
  assert.equal(comparison.metrics[0].baselineSeconds, 4);
});

test("two runs without a model label are unverified, not a match", () => {
  const compatibility = compareLiveConfiguration(
    snapshot(RUN_A, { model: null }),
    snapshot(RUN_B, { model: null }),
  );
  assert.equal(compatibility.verdict, "unverified");
  assert.deepEqual(compatibility.unknown, ["Model label"]);
});

test("a different task, digest or step set differs", () => {
  const base = snapshot(RUN_A);
  assert.deepEqual(
    compareLiveConfiguration(base, snapshot(RUN_B, { task: "other" }))
      .differing,
    ["Task"],
  );
  assert.deepEqual(
    compareLiveConfiguration(
      base,
      snapshot(RUN_B, { digest: "other-digest-value" }),
    ).differing,
    ["Configuration digest"],
  );
  const reshaped = snapshot(RUN_B, {
    steps: [
      { id: "sum", timing: { queue: 1, execution: 3, cpu: 2 } },
      { id: "extra", timing: { queue: 1, execution: 1, cpu: 1 } },
    ],
  });
  assert.deepEqual(compareLiveConfiguration(base, reshaped).differing, [
    "Steps recorded",
  ]);
});

test("an unfinished step makes the totals unavailable, never zero", () => {
  const baseline = snapshot(RUN_A);
  const candidate = snapshot(RUN_B, {
    state: "running",
    steps: [{ id: "sum", timing: null }],
  });
  const metrics = liveMetricDeltas(baseline, candidate);
  for (const metric of metrics) {
    assert.equal(metric.candidateSeconds, null, metric.id);
    assert.equal(metric.deltaSeconds, null, metric.id);
    assert.equal(metric.ratio, null, metric.id);
  }
  const [step] = alignLiveSteps(baseline, candidate);
  assert.equal(step.candidate, null);
  assert.notEqual(step.baseline, null);
});

test("missing CPU time is unavailable and does not hide the other timings", () => {
  const baseline = snapshot(RUN_A);
  const candidate = snapshot(RUN_B, {
    steps: [{ id: "sum", timing: { queue: 1, execution: 3, cpu: null } }],
  });
  const byId = Object.fromEntries(
    liveMetricDeltas(baseline, candidate).map((m) => [m.id, m]),
  );
  assert.equal(byId.cpu.candidateSeconds, null);
  assert.equal(byId.cpu.deltaSeconds, null);
  assert.equal(byId.total.deltaSeconds, 0);
});

test("a step on one side only keeps null for the other side", () => {
  const baseline = snapshot(RUN_A, {
    steps: [
      { id: "only-baseline", timing: { queue: 1, execution: 1, cpu: 1 } },
    ],
  });
  const candidate = snapshot(RUN_B, {
    steps: [
      { id: "only-candidate", timing: { queue: 1, execution: 1, cpu: 1 } },
    ],
  });
  const steps = alignLiveSteps(baseline, candidate);
  assert.deepEqual(
    steps.map((s) => [s.stepId, s.baseline === null, s.candidate === null]),
    [
      ["only-baseline", false, true],
      ["only-candidate", true, false],
    ],
  );
});

test("nested steps add a limitation about overlapping step times", () => {
  const nested = snapshot(RUN_A, {
    steps: [
      { id: "root", timing: { queue: 0, execution: 4, cpu: 1 } },
      {
        id: "child",
        timing: { queue: 0, execution: 2, cpu: 1 },
        parent: "root",
      },
    ],
  });
  const plain = snapshot(RUN_B, {
    steps: [
      { id: "root", timing: { queue: 0, execution: 4, cpu: 1 } },
      { id: "child", timing: { queue: 0, execution: 2, cpu: 1 } },
    ],
  });
  assert.ok(
    buildLiveComparison(nested, plain).limitations.some((l) =>
      l.includes("nested"),
    ),
  );
  assert.ok(
    !buildLiveComparison(plain, plain).limitations.some((l) =>
      l.includes("nested"),
    ),
  );
});

test("the page names a requested run that is not found and substitutes none", () => {
  const model = buildLiveComparePage({
    runs: headers(snapshot(RUN_A)),
    listError: null,
    requested: { run: RUN_C, baseline: RUN_A },
    snapshots: new Map([
      [RUN_C, { status: "not-found" } as const],
      [RUN_A, ready(snapshot(RUN_A))],
    ]),
  });
  assert.deepEqual(model.candidate, {
    status: "not-found",
    requestedId: RUN_C,
  });
  assert.equal(model.baseline.status, "selected");
  assert.equal(model.comparison, null);
});

test("choosing one run for both roles compares nothing", () => {
  const run = snapshot(RUN_A);
  const model = buildLiveComparePage({
    runs: headers(run),
    listError: null,
    requested: { run: RUN_A, baseline: RUN_A },
    snapshots: new Map([[RUN_A, ready(run)]]),
  });
  assert.equal(model.sameRun, true);
  assert.equal(model.comparison, null);
});

test("a selected run beyond the loaded list stays in its own picker only", () => {
  const listed = snapshot(RUN_A);
  const older = snapshot(RUN_C);
  const model = buildLiveComparePage({
    runs: headers(listed),
    listError: null,
    requested: { run: RUN_C, baseline: RUN_A },
    snapshots: new Map([
      [RUN_C, ready(older)],
      [RUN_A, ready(listed)],
    ]),
  });
  assert.ok(model.candidateOptions.some((o) => o.id === RUN_C));
  assert.ok(!model.baselineOptions.some((o) => o.id === RUN_C));
  assert.ok(!model.candidateOptions.some((o) => o.id === RUN_A));
  assert.notEqual(model.comparison, null);
  assert.equal(model.source, "live");
});

test("a run that has not finished adds a visible notice", () => {
  const running = snapshot(RUN_B, {
    state: "running",
    steps: [{ id: "sum", timing: null }],
  });
  const model = buildLiveComparePage({
    runs: headers(snapshot(RUN_A), running),
    listError: null,
    requested: { run: RUN_B, baseline: RUN_A },
    snapshots: new Map([
      [RUN_B, ready(running)],
      [RUN_A, ready(snapshot(RUN_A))],
    ]),
  });
  assert.ok(model.warnings.some((w) => w.includes("has not finished")));
});

function fakeApi({
  page,
  snapshots,
}: {
  page: Awaited<ReturnType<LiveCompareApi["runPage"]>>;
  snapshots: Record<string, Awaited<ReturnType<LiveCompareApi["runSnapshot"]>>>;
}) {
  const asked: string[] = [];
  const api: LiveCompareApi = {
    runPage: async () => page,
    runSnapshot: async (id) => {
      asked.push(id);
      return (
        snapshots[id] ?? { ok: false, kind: "not_found", message: "not found" }
      );
    },
  };
  return { api, asked };
}

test("a failed run list is reported as unavailable, not as no runs", async () => {
  const { api } = fakeApi({
    page: { ok: false, kind: "unavailable", message: "worker down" },
    snapshots: {},
  });
  const model = await loadLiveComparePageWith(api, {});
  assert.equal(model.runsUnavailable, true);
  assert.ok(model.warnings.some((w) => w.includes("worker down")));
});

test("the loader reads only well-formed requested ids and never substitutes", async () => {
  const run = snapshot(RUN_A);
  const { api, asked } = fakeApi({
    page: { ok: true, data: { runs: headers(run), next_cursor: null } },
    snapshots: { [RUN_A]: { ok: true, data: run } },
  });
  const model = await loadLiveComparePageWith(api, {
    run: "not-a-uuid",
    baseline: RUN_A,
  });
  assert.deepEqual(asked, [RUN_A]);
  assert.deepEqual(model.candidate, {
    status: "not-found",
    requestedId: "not-a-uuid",
  });
  assert.equal(model.baseline.status, "selected");
  assert.equal(model.runsUnavailable, false);
});

test("an unreadable snapshot is a notice, not a missing run", async () => {
  const { api } = fakeApi({
    page: { ok: true, data: { runs: [], next_cursor: null } },
    snapshots: {
      [RUN_A]: { ok: false, kind: "unavailable", message: "timeout" },
    },
  });
  const model = await loadLiveComparePageWith(api, { run: RUN_A });
  assert.notEqual(model.candidate.status, "not-found");
  assert.ok(model.warnings.some((w) => w.includes("timeout")));
});
