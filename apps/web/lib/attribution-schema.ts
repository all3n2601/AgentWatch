import { z } from "zod";
import type {
  AttributionItem,
  AttributionRecord,
  ModelIdentityView,
  ModelPredictionView,
  ModelStatusView,
  RulesVerdictView,
} from "@agentwatch/sdk";
import { MAX_LIVE_CURSOR } from "./live-api-schema";

// Runtime validation of B03 attribution responses (api/openapi/attribution.json). The page
// envelope is validated as a whole, since its cursor and model status drive polling. Each row
// is validated on its own (lib/attribution-view.ts), so one malformed row is shown as malformed
// while the others still render. Objects are loose: the service may add fields compatibly.

const sequence = z.number().int().nonnegative().max(MAX_LIVE_CURSOR);
const timestamp = z.iso.datetime({ offset: true });
const finite = z.number().finite();
const fraction = finite.min(0).max(1);
const seconds = finite.min(0).nullable();

export const MODEL_STATES = [
  "not_configured",
  "not_promoted_refused",
  "ready_not_promoted",
  "ready_promoted",
  "load_failed",
] as const;
export type ModelState = (typeof MODEL_STATES)[number];

export const MODEL_OUTCOMES = [
  "predicted",
  "abstained",
  "not_scored_step_state",
  "unavailable",
] as const;
export type ModelOutcome = (typeof MODEL_OUTCOMES)[number];

export const TELEMETRY_STATUSES = [
  "present",
  "empty",
  "missing",
  "no_overlap",
  "unaligned",
] as const;
export type TelemetryStatus = (typeof TELEMETRY_STATUSES)[number];

/**
 * The latest feature definition (ADR 0022): the worker writes `step-features-v3` rows when it
 * serves a pair trained on steps-v1.5, and `step-features-v2` rows (ADR 0020) for a pair
 * trained on steps-v1.4 or when no pair is served; the model status names which
 * (`feature_version`, absent from an older worker's status, which means v2). Rows stored
 * before steps-v1.4 are `step-features-v1`. All three stay readable and are shown in their own
 * feature-version group. Any other version is malformed.
 */
export const FEATURE_VERSION = "step-features-v3";
export const FEATURE_VERSION_V2 = "step-features-v2";
export const FEATURE_VERSION_V1 = "step-features-v1";
export const READABLE_FEATURE_VERSIONS = [
  FEATURE_VERSION_V1,
  FEATURE_VERSION_V2,
  FEATURE_VERSION,
] as const;

export const modelIdentitySchema = z.looseObject({
  training_version: z.string(),
  calibration_version: z.string(),
  classifier_sha256: z.string(),
  regressor_sha256: z.string(),
  preprocessing_sha256: z.string(),
  calibration_sha256: z.string(),
  temperature: finite,
  abstention_threshold: fraction,
  class_order: z.array(z.string()),
  blocks_promotion: z.boolean(),
}) satisfies z.ZodType<ModelIdentityView>;

export const modelStatusSchema = z.looseObject({
  state: z.enum(MODEL_STATES),
  reason: z.string().nullable(),
  identity: modelIdentitySchema.nullable(),
  not_promoted: z.boolean().nullable(),
  serving_key: z.string().min(1),
  // Optional for workers from before step-features-v3, which wrote only v2 rows.
  feature_version: z
    .string()
    .min(1)
    .nullish()
    .transform((version) => version ?? FEATURE_VERSION_V2),
}) satisfies z.ZodType<ModelStatusView>;

const rulesVerdictSchema = z.looseObject({
  version: z.string().min(1),
  verdict: z.string(),
}) satisfies z.ZodType<RulesVerdictView>;

const modelPredictionSchema = z.looseObject({
  state: z.enum(MODEL_STATES),
  reason: z.string().nullable(),
  training_version: z.string().nullable(),
  calibration_version: z.string().nullable(),
  not_promoted: z.boolean().nullable(),
  outcome: z.enum(MODEL_OUTCOMES),
  predicted_class: z.string().nullable(),
  confidence: fraction.nullable(),
  abstention_threshold: fraction.nullable(),
  abstained: z.boolean().nullable(),
  calibrated_probabilities: z.record(z.string(), fraction).nullable(),
  excess_fraction_estimate: fraction.nullable(),
}) satisfies z.ZodType<ModelPredictionView>;

const tick = z.number().int().nonnegative();
const v1Features = {
  queue_seconds: seconds,
  execution_seconds: seconds,
  duration_seconds: seconds,
  cpu_seconds: seconds,
  queue_fraction: fraction.nullable(),
  cpu_pressure_max_avg10: finite.min(0).max(100).nullable(),
  cpu_pressure_available: z.boolean(),
  cgroup_throttled_usec_delta: finite.min(0).nullable(),
  cgroup_available: z.boolean(),
  telemetry_sample_count: z.number().int().nonnegative(),
  telemetry_coverage: fraction.nullable(),
};
const featureRowEnvelope = {
  run_id: z.uuid(),
  step_id: z.string().min(1),
  window: z.looseObject({
    clock_id: z.string().min(1),
    started_tick_ns: tick.nullable(),
    finished_tick_ns: tick.nullable(),
  }),
  timings: z.looseObject({
    queue_seconds: seconds,
    execution_seconds: seconds,
    duration_seconds: seconds,
    cpu_seconds: seconds,
  }),
  telemetry: z.looseObject({
    status: z.enum(TELEMETRY_STATUSES),
    sample_count: z.number().int().nonnegative(),
    coverage: fraction.nullable(),
    declared_interval_seconds: finite.positive().nullable(),
    observed_interval_seconds: finite.positive().nullable(),
  }),
};

/**
 * The web app's copy of a `step-features-v1` FeatureRow (packages/features, `live.py`), for
 * rows stored before step-features-v2. The API leaves `feature_row` untyped; ranges follow the
 * Python model so an out-of-range value is reported as malformed rather than displayed.
 */
export const featureRowV1Schema = z.looseObject({
  ...featureRowEnvelope,
  feature_version: z.literal(FEATURE_VERSION_V1),
  features: z.looseObject(v1Features),
});

/**
 * The web app's copy of a `step-features-v2` FeatureRow (packages/features, `live_v2.py`):
 * the v1 row plus the CPU counter features and their bracketing readings. The counter rates
 * have no upper bound: a CPU usage rate counts cores, and a stall fraction is kept as measured.
 */
const v2Features = {
  ...v1Features,
  cpu_psi_stall_fraction: finite.min(0).nullable(),
  cgroup_psi_stall_fraction: finite.min(0).nullable(),
  cgroup_cpu_usage_rate: finite.min(0).nullable(),
  cpu_window_seconds: finite.positive().nullable(),
};
export const featureRowV2Schema = z.looseObject({
  ...featureRowEnvelope,
  feature_version: z.literal(FEATURE_VERSION_V2),
  features: z.looseObject(v2Features),
  counter_sample_ids: z.array(z.uuid()),
});

/** Above this, a model server stall fraction is null in step-features-v3 (ADR 0022). */
export const MAX_MODEL_SERVER_STALL_FRACTION = 1.05;
const modelServerFraction = finite
  .min(0)
  .max(MAX_MODEL_SERVER_STALL_FRACTION)
  .nullable();

/**
 * The web app's copy of a `step-features-v3` FeatureRow (packages/features, `live_v3.py`): the
 * v2 row plus the model server's cgroup CPU stall over a model call's edge readings and the
 * readings it used. Only an executed model call has those values.
 */
export const featureRowV3Schema = z.looseObject({
  ...featureRowEnvelope,
  step_type: z.string().min(1),
  feature_version: z.literal(FEATURE_VERSION),
  features: z.looseObject({
    ...v2Features,
    model_server_psi_stall_fraction: modelServerFraction,
    model_server_psi_full_stall_fraction: modelServerFraction,
  }),
  counter_sample_ids: z.array(z.uuid()),
  model_server_sample_ids: z.array(z.uuid()),
});
export type FeatureRowV1 = z.infer<typeof featureRowV1Schema>;
export type FeatureRowV2 = z.infer<typeof featureRowV2Schema>;
export type FeatureRowV3 = z.infer<typeof featureRowV3Schema>;
export type FeatureRow = FeatureRowV1 | FeatureRowV2 | FeatureRowV3;

export const attributionRecordSchema = z.looseObject({
  run_id: z.uuid(),
  step_id: z.string().min(1),
  step_state: z.enum(["completed", "failed", "cancelled"]),
  feature_version: z.string().min(1),
  feature_row: z.record(z.string(), z.unknown()),
  missing_inputs: z.array(z.string()),
  telemetry_status: z.enum(TELEMETRY_STATUSES),
  rules: rulesVerdictSchema,
  model: modelPredictionSchema,
}) satisfies z.ZodType<AttributionRecord>;
export type AttributionRecordData = z.infer<typeof attributionRecordSchema>;

export const attributionItemSchema = z.looseObject({
  sequence,
  serving_key: z.string().min(1),
  committed_at: timestamp,
  step_terminal_received_at: timestamp,
  evidence_changed: z.boolean(),
  record: attributionRecordSchema,
}) satisfies z.ZodType<AttributionItem>;
export type AttributionItemData = z.infer<typeof attributionItemSchema>;

/**
 * A page as received. Only `sequence` is required of each row here: the cursor must advance
 * past every row, valid or not, and the rest is checked per row.
 */
export const attributionPageSchema = z.looseObject({
  run_id: z.uuid(),
  model: modelStatusSchema,
  attributions: z.array(z.looseObject({ sequence })),
  next_cursor: sequence.nullable(),
});
export type AttributionPageData = z.infer<typeof attributionPageSchema>;
export type ModelStatus = z.infer<typeof modelStatusSchema>;
export type ReceivedItem = AttributionPageData["attributions"][number];
