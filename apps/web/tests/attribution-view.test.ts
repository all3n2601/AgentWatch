import assert from "node:assert/strict";
import test from "node:test";
import {
  attributionPageSchema,
  EMPTY_HISTORY_SHA256,
  FEATURE_VERSION,
  FEATURE_VERSION_V1,
  FEATURE_VERSION_V2,
  FEATURE_VERSION_V3,
  V5_FEATURE_NAMES,
} from "../lib/attribution-schema";
import {
  attributionRow,
  comparisonDisplay,
  comparisonGroups,
  hasMixedEvidence,
  probabilityEntries,
  rulesCoverageNote,
  rulesVerdictLabel,
  secondsReading,
  type AttributionRow,
  type MalformedRow,
  type ValidRow,
} from "../lib/attribution-view";
import {
  attributionItem,
  attributionPage,
  attributionRecord,
  CONFIDENT_CPU,
  CONFIDENT_INFERENCE,
  CURRENT_KEY,
  EARLIER_KEY,
  featureRow,
  modelStatus,
  scored,
  SERVED_FEATURE_VERSION,
  UNCERTAIN,
  unscored,
} from "./attribution-fixtures";
import { OTHER_RUN_ID, RUN_ID } from "./live-fixtures";

type Item = Parameters<typeof attributionRow>[0];

const row = (
  item: Item,
  runId = RUN_ID,
  served = SERVED_FEATURE_VERSION,
): AttributionRow => attributionRow(item, runId, CURRENT_KEY, served);

function valid(item: Item): ValidRow {
  const result = row(item);
  assert.equal(result.kind, "valid", JSON.stringify(result));
  return result as ValidRow;
}

function malformed(item: Item): MalformedRow {
  const result = row(item);
  assert.equal(result.kind, "malformed");
  return result as MalformedRow;
}

const withModel = (model: Record<string, unknown>, extra = {}) =>
  attributionItem(1, attributionRecord(RUN_ID, "step-1", { model, ...extra }));

test("a page with one malformed row still parses, and only that row is malformed", () => {
  const page = attributionPageSchema.parse(
    attributionPage(RUN_ID, [
      attributionItem(1, attributionRecord(RUN_ID, "good")),
      { sequence: 2, record: { step_id: "bad" } },
    ]),
  );
  const rows = page.attributions.map((item) => row(item));
  assert.equal(rows[0].kind, "valid");
  assert.equal(rows[1].kind, "malformed");
  assert.equal(rows[1].stepId, "bad");
});

test("a page without a sequence on a row is rejected, since the cursor could not pass it", () => {
  const page = attributionPage(RUN_ID, [{ record: {} } as never]);
  assert.equal(attributionPageSchema.safeParse(page).success, false);
});

test("measured zero stays zero and missing readings stay null", () => {
  const feature = featureRow(RUN_ID, "step-1", {
    timings: {
      queue_seconds: 0,
      execution_seconds: 1.2,
      duration_seconds: 1.2,
      cpu_seconds: null,
    },
    coverage: null,
    throttledUsec: 0,
  });
  const result = valid(
    attributionItem(
      1,
      attributionRecord(RUN_ID, "step-1", {
        feature,
        model: scored(CONFIDENT_CPU, { excess: 0 }),
        verdict: "cpu_sandbox",
      }),
    ),
  );
  assert.equal(result.feature.timings.queue_seconds, 0);
  assert.equal(result.feature.timings.cpu_seconds, null);
  assert.equal(result.feature.telemetry.coverage, null);
  assert.equal(result.feature.features.cgroup_throttled_usec_delta, 0);
  assert.equal(result.model.excess_fraction_estimate, 0);
  assert.deepEqual(secondsReading(0), { value: 0, unit: "ms" });
  assert.deepEqual(secondsReading(null), { value: null, unit: "s" });
  assert.deepEqual(secondsReading(2.5), { value: 2.5, unit: "s" });
});

test("an abstention is its own state, never none, and is not counted as a comparison", () => {
  const result = valid(withModel(scored(UNCERTAIN), { verdict: "none" }));
  assert.equal(result.model.outcome, "abstained");
  assert.equal(result.model.predicted_class, null);
  assert.equal(result.comparison, "model_abstained");
  assert.equal(hasMixedEvidence(result), false);
});

test("confidence equal to the threshold is a prediction, as the worker serves it", () => {
  const probabilities = {
    none: 0.153,
    cpu_sandbox: 0.647,
    inference: 0.1,
    retrieval: 0.1,
  };
  const result = valid(
    withModel(scored(probabilities), { verdict: "cpu_sandbox" }),
  );
  assert.equal(result.model.outcome, "predicted");
  assert.equal(result.comparison, "agree");
});

test("rules and model naming different resources is mixed evidence; so is changed evidence", () => {
  const differ = valid(
    withModel(scored(CONFIDENT_INFERENCE), { verdict: "cpu_sandbox" }),
  );
  assert.equal(differ.comparison, "differ");
  assert.equal(hasMixedEvidence(differ), true);

  const changed = valid(
    attributionItem(1, attributionRecord(RUN_ID, "step-1"), {
      evidenceChanged: true,
    }),
  );
  assert.equal(changed.comparison, "agree");
  assert.equal(hasMixedEvidence(changed), true);
});

test("an unrecognised rules verdict keeps its raw string and is not compared", () => {
  const result = valid(
    withModel(scored(CONFIDENT_CPU), { verdict: "gpu_memory" }),
  );
  assert.equal(result.comparison, "verdict_unrecognised");
  assert.equal(rulesVerdictLabel("gpu_memory"), "Unrecognised: gpu_memory");
  assert.equal(rulesVerdictLabel("cpu_sandbox"), "CPU sandbox");
});

test("the rules-v1 coverage note applies to rules-v1 builds only", () => {
  assert.ok(rulesCoverageNote("rules-v1"));
  assert.ok(rulesCoverageNote("rules-v1+1bf54c19"));
  assert.equal(rulesCoverageNote("rules-v2+abcd1234"), null);
  assert.equal(rulesCoverageNote("rules-v10"), null);
});

test("rows without a model output are rules only, with their reasons kept", () => {
  for (const [model, stepState] of [
    [
      unscored("unavailable", {
        state: "not_configured",
        reason: "not_configured",
      }),
      "completed",
    ],
    [unscored("unavailable", { reason: "prediction_failed" }), "completed"],
    [unscored("not_scored_step_state"), "failed"],
  ] as const) {
    const result = valid(withModel(model, { stepState }));
    assert.equal(result.comparison, "no_model_output");
  }
});

test("contradictory rows are malformed, with a reason for each contradiction", () => {
  const cases: [string, Item][] = [
    [
      "abstained flag",
      withModel({ ...scored(CONFIDENT_CPU), abstained: true }),
    ],
    [
      "class not the top",
      withModel({ ...scored(CONFIDENT_CPU), predicted_class: "retrieval" }),
    ],
    [
      "abstention names a class",
      withModel({ ...scored(UNCERTAIN), predicted_class: "cpu_sandbox" }),
    ],
    [
      "predicted below threshold",
      withModel({
        ...scored(UNCERTAIN),
        outcome: "predicted",
        abstained: false,
        predicted_class: "cpu_sandbox",
      }),
    ],
    [
      "confidence missing",
      withModel({ ...scored(CONFIDENT_CPU), confidence: null }),
    ],
    [
      "unavailable with values",
      withModel({
        ...unscored("unavailable", { reason: "prediction_failed" }),
        confidence: 0.9,
      }),
    ],
    ["unavailable without reason", withModel(unscored("unavailable"))],
    ["completed step not scored", withModel(unscored("not_scored_step_state"))],
    [
      "failed step scored",
      withModel(scored(CONFIDENT_CPU), { stepState: "failed" }),
    ],
    [
      "not promoted label",
      withModel({ ...scored(CONFIDENT_CPU), not_promoted: false }),
    ],
    [
      "probabilities do not sum to 1",
      withModel(
        scored({ none: 0.2, cpu_sandbox: 0.9, inference: 0, retrieval: 0 }),
      ),
    ],
  ];
  for (const [name, item] of cases) {
    const result = malformed(item);
    assert.ok(result.reasons.length > 0, name);
    assert.equal(result.stepId, "step-1", name);
  }
});

test("a feature row that disagrees with its record is malformed", () => {
  const otherStep = attributionItem(
    1,
    attributionRecord(RUN_ID, "step-1", {
      feature: featureRow(RUN_ID, "step-2"),
    }),
  );
  assert.match(malformed(otherStep).reasons.join(" "), /another step/);

  const feature = featureRow(RUN_ID, "step-1");
  (feature.features as Record<string, unknown>).queue_seconds = 9;
  const timings = attributionItem(
    1,
    attributionRecord(RUN_ID, "step-1", { feature }),
  );
  assert.match(malformed(timings).reasons.join(" "), /Timing features/);

  const negative = featureRow(RUN_ID, "step-1", {
    timings: {
      queue_seconds: -1,
      execution_seconds: 1,
      duration_seconds: 1,
      cpu_seconds: 1,
    },
  });
  malformed(
    attributionItem(
      1,
      attributionRecord(RUN_ID, "step-1", { feature: negative }),
    ),
  );
});

/** A record stored before step-features-v2: a v1 feature row, without counter fields. */
function v1Record(
  stepId: string,
  extra: Parameters<typeof attributionRecord>[2] = {},
) {
  const feature = featureRow(RUN_ID, stepId, { counters: false });
  const features = feature.features as Record<string, unknown>;
  for (const name of [
    "cpu_psi_stall_fraction",
    "cgroup_psi_stall_fraction",
    "cgroup_cpu_usage_rate",
    "cpu_window_seconds",
  ])
    delete features[name];
  delete feature.counter_sample_ids;
  feature.feature_version = FEATURE_VERSION_V1;
  const record = attributionRecord(RUN_ID, stepId, { ...extra, feature });
  record.feature_version = FEATURE_VERSION_V1;
  return record;
}

test("a stored step-features-v1 row is read with the v1 definition, not as malformed", () => {
  assert.equal(FEATURE_VERSION, "step-features-v5");
  assert.equal(FEATURE_VERSION_V3, "step-features-v3");
  assert.equal(FEATURE_VERSION_V2, "step-features-v2");
  const result = valid(attributionItem(1, v1Record("step-1")));
  assert.equal(result.featureVersion, "step-features-v1");
  assert.equal(result.currentFeatures, false);
  assert.equal(valid(withModel(scored(CONFIDENT_CPU))).currentFeatures, true);
});

test("a feature version this view does not know is malformed", () => {
  const feature = featureRow(RUN_ID, "step-1");
  feature.feature_version = "step-features-v9";
  const record = attributionRecord(RUN_ID, "step-1", { feature });
  record.feature_version = "step-features-v9";
  assert.match(
    malformed(attributionItem(1, record)).reasons.join(" "),
    /step-features-v9 is not one this view reads/,
  );
  // A v1 record whose row claims v2 is caught by the version check.
  const mixed = v1Record("step-1");
  (mixed.feature_row as Record<string, unknown>).feature_version =
    FEATURE_VERSION;
  malformed(attributionItem(1, mixed));
});

test("a v1 run that gets a v2 pass under one key shows two labelled groups", () => {
  const rows = [
    row(attributionItem(1, v1Record("step-1"))),
    row(attributionItem(2, v1Record("step-2"))),
    row(attributionItem(3, attributionRecord(RUN_ID, "step-1"))),
    row(attributionItem(4, attributionRecord(RUN_ID, "step-2"))),
  ];
  assert.ok(rows.every((r) => r.kind === "valid"));
  const groups = comparisonGroups(rows);
  assert.deepEqual(
    groups.map((g) => [g.featureVersion, g.current, g.currentFeatures, g.rows]),
    [
      ["step-features-v2", true, true, 2],
      ["step-features-v1", true, false, 2],
    ],
  );
});

test("missing counter brackets stay null, and a window without its stall fraction is malformed", () => {
  const missing = featureRow(RUN_ID, "step-1", { counters: false });
  valid(
    attributionItem(
      1,
      attributionRecord(RUN_ID, "step-1", { feature: missing }),
    ),
  );

  const feature = featureRow(RUN_ID, "step-1");
  (feature.features as Record<string, unknown>).cpu_psi_stall_fraction = null;
  assert.match(
    malformed(
      attributionItem(1, attributionRecord(RUN_ID, "step-1", { feature })),
    ).reasons.join(" "),
    /CPU counter window/,
  );
  const negative = featureRow(RUN_ID, "step-1");
  (negative.features as Record<string, unknown>).cgroup_cpu_usage_rate = -0.5;
  malformed(
    attributionItem(
      1,
      attributionRecord(RUN_ID, "step-1", { feature: negative }),
    ),
  );
});

test("counter features need exactly their two readings each, and a started step", () => {
  const reasonsFor = (change: (feature: Record<string, unknown>) => void) => {
    const feature = featureRow(RUN_ID, "step-1");
    change(feature);
    return malformed(
      attributionItem(1, attributionRecord(RUN_ID, "step-1", { feature })),
    ).reasons.join(" ");
  };
  const ids = (feature: Record<string, unknown>) =>
    feature.counter_sample_ids as string[];
  assert.match(
    reasonsFor((f) => ids(f).pop()),
    /exactly its two bracketing readings/,
  );
  assert.match(
    reasonsFor((f) => {
      (f.features as Record<string, unknown>).cgroup_cpu_usage_rate = null;
    }),
    /exactly its two bracketing readings/,
  );
  assert.match(
    reasonsFor((f) => {
      ids(f)[1] = ids(f)[0];
    }),
    /repeat/,
  );
  assert.match(
    reasonsFor((f) => {
      (f.window as Record<string, unknown>).started_tick_ns = null;
    }),
    /never started has counter features/,
  );
});

test("a record of another run is malformed, never shown under the selected run", () => {
  const item = attributionItem(
    1,
    attributionRecord(OTHER_RUN_ID, "step-1", {
      feature: featureRow(OTHER_RUN_ID, "step-1"),
    }),
  );
  const result = row(item, RUN_ID);
  assert.equal(result.kind, "malformed");
});

test("comparison groups never combine serving keys, and keep each key's versions", () => {
  const rows = [
    row(
      attributionItem(
        1,
        attributionRecord(RUN_ID, "old-1", {
          verdict: "cpu_sandbox",
          model: scored(CONFIDENT_CPU, {
            trainingVersion: "training-v1+synthetic",
          }),
        }),
        { servingKey: EARLIER_KEY },
      ),
    ),
    row(
      attributionItem(
        2,
        attributionRecord(RUN_ID, "new-1", {
          verdict: "cpu_sandbox",
          model: scored(CONFIDENT_CPU),
        }),
      ),
    ),
    row(
      attributionItem(
        3,
        attributionRecord(RUN_ID, "new-2", {
          verdict: "cpu_sandbox",
          model: scored(CONFIDENT_INFERENCE),
        }),
      ),
    ),
    row(
      attributionItem(
        4,
        attributionRecord(RUN_ID, "new-3", { model: scored(UNCERTAIN) }),
      ),
    ),
    row(
      attributionItem(
        5,
        attributionRecord(RUN_ID, "new-4", {
          model: unscored("not_scored_step_state"),
          stepState: "cancelled",
        }),
      ),
    ),
    row({ sequence: 6 }),
  ];
  const groups = comparisonGroups(rows);
  assert.equal(groups.length, 2);
  const [current, earlier] = groups;
  assert.equal(current.current, true);
  assert.equal(current.rows, 4);
  assert.deepEqual(current.counts, {
    agree: 1,
    differ: 1,
    model_abstained: 1,
    no_model_output: 1,
    verdict_unrecognised: 0,
  });
  assert.equal(earlier.current, false);
  assert.equal(earlier.servingKey, EARLIER_KEY);
  assert.deepEqual(earlier.trainingVersions, ["training-v1+synthetic"]);
  assert.equal(earlier.counts.agree, 1);
});

test("probabilities are listed most probable first", () => {
  assert.deepEqual(
    probabilityEntries(CONFIDENT_INFERENCE).map((entry) => entry.id),
    ["inference", "none", "retrieval", "cpu_sandbox"],
  );
  assert.deepEqual(probabilityEntries(null), []);
});

/** A feature row edited after it was built, to break one invariant at a time. */
function editedFeature(
  edit: (row: {
    telemetry: Record<string, unknown>;
    features: Record<string, unknown>;
  }) => void,
) {
  const feature = featureRow(RUN_ID, "step-1") as unknown as {
    telemetry: Record<string, unknown>;
    features: Record<string, unknown>;
  };
  edit(feature);
  return attributionItem(
    1,
    attributionRecord(RUN_ID, "step-1", {
      feature: feature as unknown as Record<string, unknown>,
    }),
  );
}

test("present telemetry must have samples, and only present telemetry has them", () => {
  const presentWithout = editedFeature(({ telemetry, features }) => {
    telemetry.sample_count = 0;
    features.telemetry_sample_count = 0;
    telemetry.observed_interval_seconds = null;
  });
  assert.match(malformed(presentWithout).reasons.join(" "), /sample count/);

  const emptyWith = featureRow(RUN_ID, "step-1", {
    status: "empty",
    coverage: null,
  });
  assert.match(
    malformed(
      attributionItem(
        1,
        attributionRecord(RUN_ID, "step-1", { feature: emptyWith }),
      ),
    ).reasons.join(" "),
    /sample count/,
  );
});

test("coverage must be null for missing, empty and unaligned telemetry", () => {
  for (const status of ["missing", "empty", "unaligned"]) {
    const feature = featureRow(RUN_ID, "step-1", {
      status,
      sampleCount: 0,
      coverage: 0,
      pressure: null,
      throttledUsec: null,
    });
    const result = malformed(
      attributionItem(1, attributionRecord(RUN_ID, "step-1", { feature })),
    );
    assert.match(result.reasons.join(" "), /coverage value/, status);
  }
  // no_overlap has a sampler stream, so its coverage may be a measured 0.
  const noOverlap = featureRow(RUN_ID, "step-1", {
    status: "no_overlap",
    sampleCount: 0,
    coverage: 0,
    pressure: null,
    throttledUsec: null,
  });
  valid(
    attributionItem(
      1,
      attributionRecord(RUN_ID, "step-1", { feature: noOverlap }),
    ),
  );
});

test("an observed sampling interval needs at least two samples", () => {
  const one = featureRow(RUN_ID, "step-1", { sampleCount: 1 });
  (one.telemetry as Record<string, unknown>).observed_interval_seconds = 0.25;
  assert.match(
    malformed(
      attributionItem(1, attributionRecord(RUN_ID, "step-1", { feature: one })),
    ).reasons.join(" "),
    /at least two samples/,
  );
  valid(
    attributionItem(
      1,
      attributionRecord(RUN_ID, "step-1", {
        feature: featureRow(RUN_ID, "step-1", { sampleCount: 2 }),
      }),
    ),
  );
});

test("queue_fraction must equal queue_seconds / duration_seconds within 1e-6", () => {
  const off = editedFeature(({ features }) => {
    features.queue_fraction = (features.queue_fraction as number) + 1e-5;
  });
  assert.match(malformed(off).reasons.join(" "), /queue_fraction/);

  const close = editedFeature(({ features }) => {
    features.queue_fraction = (features.queue_fraction as number) + 1e-7;
  });
  valid(close);

  const missingFraction = editedFeature(({ features }) => {
    features.queue_fraction = null;
  });
  assert.match(malformed(missingFraction).reasons.join(" "), /queue_fraction/);
});

test("queue_fraction is null when a timing is missing or the duration is zero", () => {
  const cases = [
    {
      queue_seconds: null,
      execution_seconds: 1,
      duration_seconds: 1,
      cpu_seconds: 1,
    },
    {
      queue_seconds: 0.5,
      execution_seconds: 1,
      duration_seconds: null,
      cpu_seconds: 1,
    },
    {
      queue_seconds: 0,
      execution_seconds: 0,
      duration_seconds: 0,
      cpu_seconds: 0,
    },
  ];
  for (const timings of cases) {
    const feature = featureRow(RUN_ID, "step-1", { timings });
    // The fixture derives a null fraction for each case, as the worker does.
    valid(attributionItem(1, attributionRecord(RUN_ID, "step-1", { feature })));
    (feature.features as Record<string, unknown>).queue_fraction = 0;
    assert.match(
      malformed(
        attributionItem(1, attributionRecord(RUN_ID, "step-1", { feature })),
      ).reasons.join(" "),
      /queue_fraction/,
      JSON.stringify(timings),
    );
  }
});

test("rules and model both saying none is agreement, labelled Agree", () => {
  const result = valid(
    withModel(
      scored({
        none: 0.9,
        cpu_sandbox: 0.04,
        inference: 0.03,
        retrieval: 0.03,
      }),
    ),
  );
  assert.equal(result.rules.verdict, "none");
  assert.equal(result.comparison, "agree");
  assert.equal(comparisonDisplay("agree").label, "Agree");
});

// step-features-v3 rows (ADR 0022) -------------------------------------------------------------

const SERVER_IDS = [
  "00000000-0000-4000-8000-000000000011",
  "00000000-0000-4000-8000-000000000012",
  "00000000-0000-4000-8000-000000000013",
  "00000000-0000-4000-8000-000000000014",
  "00000000-0000-4000-8000-000000000015",
  "00000000-0000-4000-8000-000000000016",
];

/** A step-features-v3 record: the v2 fixture row plus the model server features. */
function v3Record(
  stepId: string,
  {
    stepType = "model_call",
    some = 0.31 as number | null,
    full = 0.12 as number | null,
    ids = SERVER_IDS as string[],
  } = {},
) {
  const feature = featureRow(RUN_ID, stepId);
  feature.feature_version = FEATURE_VERSION_V3;
  feature.step_type = stepType;
  const features = feature.features as Record<string, unknown>;
  features.model_server_psi_stall_fraction = some;
  features.model_server_psi_full_stall_fraction = full;
  feature.model_server_sample_ids = ids;
  const record = attributionRecord(RUN_ID, stepId, { feature });
  record.feature_version = FEATURE_VERSION_V3;
  return record;
}

test("a step-features-v3 row is read and is current when the served pair uses v3", () => {
  const item = attributionItem(1, v3Record("model-call-1"));
  const current = row(item, RUN_ID, FEATURE_VERSION_V3);
  assert.equal(current.kind, "valid", JSON.stringify(current));
  assert.equal((current as ValidRow).currentFeatures, true);
  // Under an 18-input pair the worker writes v2 rows, so a v3 row is another definition.
  assert.equal((valid(item) as ValidRow).currentFeatures, false);
});

test("a v3 row without model server readings is valid with null values", () => {
  valid(
    attributionItem(
      1,
      v3Record("tool-1", { stepType: "tool", some: null, full: null, ids: [] }),
    ),
  );
});

test("model server values out of range or without their lineage are malformed", () => {
  const above = v3Record("model-call-1", { some: 1.2 });
  malformed(attributionItem(1, above));
  assert.match(
    malformed(
      attributionItem(
        1,
        v3Record("model-call-1", { ids: SERVER_IDS.slice(0, 4) }),
      ),
    ).reasons.join(" "),
    /two readings and their reads/,
  );
  assert.match(
    malformed(
      attributionItem(1, v3Record("tool-1", { stepType: "tool" })),
    ).reasons.join(" "),
    /Only an executed model call/,
  );
  assert.match(
    malformed(
      attributionItem(
        1,
        v3Record("model-call-1", {
          ids: [...SERVER_IDS.slice(0, 5), SERVER_IDS[0]],
        }),
      ),
    ).reasons.join(" "),
    /lineage IDs repeat/,
  );
});

test("v2 and v3 rows under one key form two groups, the served version's current", () => {
  const rows = [
    row(
      attributionItem(1, attributionRecord(RUN_ID, "step-1")),
      RUN_ID,
      FEATURE_VERSION_V3,
    ),
    row(attributionItem(2, v3Record("step-1")), RUN_ID, FEATURE_VERSION_V3),
  ];
  assert.ok(rows.every((r) => r.kind === "valid"));
  assert.deepEqual(
    comparisonGroups(rows).map((g) => [g.featureVersion, g.currentFeatures]),
    [
      ["step-features-v3", true],
      ["step-features-v2", false],
    ],
  );
});

// step-features-v5 rows (ADR 0025) -------------------------------------------------------------

/** Every step-features-v5 timing and context feature, in `TIMING_FEATURES` order. */
const V5_FEATURES = [
  "model_output_seconds_per_token",
  "model_prompt_seconds_per_token",
  "model_server_load_seconds",
  "model_server_unattributed_seconds",
  "model_client_outside_server_seconds",
  "model_time_to_first_output_seconds",
  "model_first_output_to_last_chunk_seconds",
  "model_request_offset_seconds",
  "model_output_tokens",
  "model_prompt_tokens",
  "model_runner_overhead_seconds",
  "gpu_utilization_mean_percent",
  "gpu_utilization_max_percent",
  "gpu_sm_clock_mean_mhz",
  "gpu_power_mean_watts",
  "gpu_memory_utilization_mean_percent",
  "previous_step_gap_seconds",
  "test_subprocess_wall_seconds",
  "test_startup_seconds",
  "test_cpu_seconds_per_wall_second",
  "test_outside_subprocess_seconds",
  "retrieval_service_wall_seconds",
  "retrieval_service_cpu_seconds",
  "retrieval_cpu_seconds_per_wall_second",
  "retrieval_outside_service_seconds",
  "host_psi_stall_fraction_before_start",
  "host_psi_peak_stall_fraction",
  "host_psi_avg10_before_start",
  "host_psi_avg10_max",
  "host_psi_avg10_change_since_run_start",
  "model_output_seconds_per_token_to_run_median",
  "model_prompt_seconds_per_token_to_run_median",
  "model_client_outside_server_seconds_to_run_median",
  "model_server_unattributed_seconds_to_run_median",
  "model_server_load_seconds_to_run_median",
  "test_subprocess_wall_seconds_to_run_median",
  "execution_seconds_to_run_median",
] as const;

/** A step-features-v5 record: the v3 fixture row plus its timings and context, mostly null. */
function v5Record(
  stepId: string,
  {
    stepType = "model_call",
    values = {} as Record<string, number | null>,
    contextIds = [] as string[],
    historyCount = 0,
    historySha256 = EMPTY_HISTORY_SHA256,
  } = {},
) {
  const record = v3Record(stepId, { stepType });
  if (stepType !== "model_call") {
    const v3Features = (
      record.feature_row as { features: Record<string, unknown> }
    ).features;
    v3Features.model_server_psi_stall_fraction = null;
    v3Features.model_server_psi_full_stall_fraction = null;
    (record.feature_row as Record<string, unknown>).model_server_sample_ids =
      [];
  }
  const feature = record.feature_row as Record<string, unknown>;
  feature.feature_version = FEATURE_VERSION;
  const features = feature.features as Record<string, unknown>;
  for (const name of V5_FEATURES) features[name] = null;
  Object.assign(features, values);
  feature.context_sample_ids = contextIds;
  feature.history_step_count = historyCount;
  feature.history_sha256 = historySha256;
  record.feature_version = FEATURE_VERSION;
  return record;
}

test("the web app's v5 feature names are the 37 step-features-v5 appends", () => {
  assert.deepEqual(V5_FEATURE_NAMES, V5_FEATURES);
});

test("a step-features-v5 row is read and is current when the served pair uses v5", () => {
  const item = attributionItem(
    1,
    v5Record("model-call-2", {
      values: {
        model_output_tokens: 37,
        model_output_seconds_per_token: 0.02,
        // A difference of two measured durations keeps its sign.
        model_first_output_to_last_chunk_seconds: -0.001,
        gpu_utilization_mean_percent: 41.5,
        previous_step_gap_seconds: 0.004,
      },
      contextIds: [SERVER_IDS[0]],
      historyCount: 1,
      historySha256: "a".repeat(64),
    }),
  );
  const current = row(item, RUN_ID, FEATURE_VERSION);
  assert.equal(current.kind, "valid", JSON.stringify(current));
  assert.equal((current as ValidRow).currentFeatures, true);
  assert.equal((valid(item) as ValidRow).currentFeatures, false);
});

test("v5 timings of another step type, a misdigested empty history, or bad values are malformed", () => {
  assert.match(
    malformed(
      attributionItem(
        1,
        v5Record("tool-1", {
          stepType: "tool",
          values: { model_output_tokens: 3 },
        }),
      ),
    ).reasons.join(" "),
    /model_output_tokens do not apply to a tool step/,
  );
  assert.match(
    malformed(
      attributionItem(
        1,
        v5Record("model-call-2", { historySha256: "a".repeat(64) }),
      ),
    ).reasons.join(" "),
    /empty history has the empty history's digest/,
  );
  malformed(
    attributionItem(
      1,
      v5Record("model-call-2", { historySha256: "not-a-digest" }),
    ),
  );
  malformed(
    attributionItem(
      1,
      v5Record("model-call-1", { values: { model_output_tokens: 2.5 } }),
    ),
  );
  malformed(
    attributionItem(
      1,
      v5Record("model-call-1", {
        values: { gpu_utilization_max_percent: 101 },
      }),
    ),
  );
});

test("an unexecuted or other step with any v5 feature or lineage is malformed", () => {
  const unexecuted = v5Record("model-call-1", {
    values: { gpu_utilization_mean_percent: 40 },
  });
  const window = (unexecuted.feature_row as { window: Record<string, unknown> })
    .window;
  window.started_tick_ns = null;
  assert.match(
    malformed(attributionItem(1, unexecuted)).reasons.join(" "),
    /never executed, or an other step, has no v5 feature/,
  );
  const otherValues: Record<string, number | null>[] = [
    { gpu_utilization_mean_percent: 40 },
    { previous_step_gap_seconds: 0.1 },
  ];
  for (const values of otherValues) {
    assert.match(
      malformed(
        attributionItem(
          1,
          v5Record("agent-run", { stepType: "other", values }),
        ),
      ).reasons.join(" "),
      /never executed, or an other step, has no v5 feature/,
    );
  }
  const plain = row(
    attributionItem(1, v5Record("agent-run", { stepType: "other" })),
    RUN_ID,
    FEATURE_VERSION,
  );
  assert.equal(plain.kind, "valid", JSON.stringify(plain));
});

test("a step-features-v4 row, the unmerged ADR 0023 definition, is malformed", () => {
  const record = v3Record("model-call-1");
  record.feature_version = "step-features-v4";
  (record.feature_row as Record<string, unknown>).feature_version =
    "step-features-v4";
  assert.match(
    malformed(attributionItem(1, record)).reasons.join(" "),
    /step-features-v4 is not one this view reads/,
  );
});

test("a model status without a feature version is an older worker's, read as v2", () => {
  for (const featureVersion of [undefined, null]) {
    const model = modelStatus();
    if (featureVersion === undefined) delete model.feature_version;
    else model.feature_version = featureVersion;
    const parsed = attributionPageSchema.safeParse(
      attributionPage(RUN_ID, [], { model }),
    );
    assert.ok(parsed.success);
    assert.equal(parsed.data.model.feature_version, FEATURE_VERSION_V2);
  }
});

test("the page's model status names the served feature version", () => {
  const page = attributionPage(RUN_ID, []);
  const parsed = attributionPageSchema.safeParse(page);
  assert.ok(parsed.success);
  assert.equal(parsed.data.model.feature_version, SERVED_FEATURE_VERSION);
});
