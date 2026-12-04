import { z } from "zod";

// Wire shapes of the platform-admin analyses (`GET /v1/admin/analysis/customer-health` and
// `/server-load`, api/openapi/identity.json). The worker judges the status rules; these schemas
// only check the shape, so a response that drifts from the contract is reported as unusable
// rather than drawn. Every nullable field is a missing value the pages show as missing.

const timestamp = z.iso.datetime({ offset: true });
const day = z.iso.date();
const count = z.number().int().nonnegative();
const share = z.number().min(0).max(1);

export const HEALTH_TONES = ["help", "watch", "ok", "wait"] as const;
export type HealthTone = (typeof HEALTH_TONES)[number];

export const STATUS_CODES = [
  "suspended",
  "not_started",
  "just_created",
  "invite_expired",
  "stuck_before_sign_up",
  "invited_waiting",
  "nobody_active",
  "stuck_after_sign_up",
  "setting_up_key",
  "stuck_before_first_run",
  "setting_up_first_run",
  "gone_quiet",
  "inactive",
  "failing_more_than_usual",
  "activity_dropped",
  "new",
  "healthy",
  "healthy_key_risk",
] as const;
export type StatusCode = (typeof STATUS_CODES)[number];

const weekSchema = z.object({ runs: count, finished: count, failed: count });
const activitySchema = z.object({
  weeks: z.array(weekSchema).length(5),
  total_runs: count,
  runs_before_this_week: count,
  first_run_at: timestamp.nullable(),
  last_run_at: timestamp.nullable(),
  failed_share: share.nullable(),
  usual_failed_share: share.nullable(),
  usual_finished_runs: count,
  typical_run_seconds: z.number().nonnegative().nullable(),
  timed_runs: count,
});
const flagSchema = z.object({
  code: z.enum([
    "key_creator_deactivated",
    "key_never_used",
    "no_recent_sign_in",
  ]),
  key_name: z.string().nullable(),
  since: timestamp.nullable(),
});
const judgementSchema = z.object({
  rule: z.string(),
  code: z.enum(STATUS_CODES),
  tone: z.enum(HEALTH_TONES),
  flags: z.array(flagSchema),
  more_flagged_keys: count,
});
const enterpriseHealthSchema = z.object({
  enterprise_id: z.uuid(),
  name: z.string(),
  slug: z.string(),
  status: z.enum(["active", "suspended"]),
  created_at: timestamp,
  journey: z.object({
    created_at: timestamp,
    first_invited_at: timestamp.nullable(),
    first_accepted_at: timestamp.nullable(),
    first_key_at: timestamp.nullable(),
    first_run_at: timestamp.nullable(),
    runs_every_week: z.boolean(),
  }),
  people: z.object({
    active: count,
    deactivated: count,
    signed_in_this_week: count,
    last_sign_in_at: timestamp.nullable(),
  }),
  invites: z.object({ open: count, oldest_open_at: timestamp.nullable() }),
  keys: z.object({
    active: count,
    revoked: count,
    used_this_week: count,
    first_active_at: timestamp.nullable(),
    last_used_at: timestamp.nullable(),
  }),
  activity: activitySchema,
  judgement: judgementSchema,
});
export const thresholdsSchema = z.object({
  stuck_days: count,
  unused_key_days: count,
  quiet_sign_in_days: count,
  week_days: count,
  usual_weeks: count,
  usual_min_finished_runs: count,
  failing_min_finished_runs: count,
  failing_min_points_above: share,
  failing_min_times_usual: count,
  drop_min_last_week_runs: count,
  drop_below_share: share,
  run_time_max_runs: count,
  key_used_update_seconds: count,
});
export const customerHealthSchema = z.object({
  as_of: timestamp,
  /** False when the worker's run-time statement ran out of time; every other figure was read. */
  run_times_available: z.boolean(),
  thresholds: thresholdsSchema,
  enterprises: z.array(enterpriseHealthSchema),
  unassigned: z.object({
    activity: activitySchema,
    judgement: judgementSchema,
  }),
});

export type CustomerHealth = z.infer<typeof customerHealthSchema>;
export type EnterpriseHealth = z.infer<typeof enterpriseHealthSchema>;
export type HealthActivity = z.infer<typeof activitySchema>;
export type HealthJudgement = z.infer<typeof judgementSchema>;
export type HealthFlag = z.infer<typeof flagSchema>;
export type HealthThresholds = z.infer<typeof thresholdsSchema>;

const busyMinuteSchema = z.object({
  minute: timestamp,
  records: count,
  batches: count,
  runs: count,
  tasks: z.array(
    z.object({ task_id: z.string().nullable(), runs: count, records: count }),
  ),
  task_count: count,
});
export const serverLoadSchema = z.object({
  as_of: timestamp,
  window: z.object({
    days: z.number().int().min(1).max(366),
    start: timestamp,
  }),
  totals: z.object({
    records: count,
    step_events: count,
    resource_samples: count,
    step_payload_bytes: count,
    sample_payload_bytes: count,
    batches: count,
    runs_with_records: count,
    runs_registered: count,
    first_minute: timestamp.nullable(),
    last_minute: timestamp.nullable(),
    active_minutes: count,
    typical_minute_records: z.number().nonnegative().nullable(),
  }),
  days: z.array(
    z.object({
      day,
      step_events: count,
      resource_samples: count,
      runs: count,
    }),
  ),
  hours: z.array(
    z.object({
      day,
      hour: z.number().int().min(0).max(23),
      step_events: count,
      resource_samples: count,
    }),
  ),
  busiest_minutes: z.array(busyMinuteSchema),
  senders: z.array(
    z.object({
      enterprise_id: z.uuid().nullable(),
      name: z.string().nullable(),
      runs_registered: count,
      runs_with_records: count,
      records: count,
      payload_bytes: count,
    }),
  ),
  weight: z.array(
    z.object({
      sampling_interval_seconds: z.number().positive().nullable(),
      runs: count,
      median_step_events: z.number().nonnegative(),
      median_resource_samples: z.number().nonnegative(),
      median_step_payload_bytes: z.number().nonnegative(),
      median_sample_payload_bytes: z.number().nonnegative(),
    }),
  ),
  storage: z.object({
    payload_bytes: count,
    earlier_payload_bytes: count,
    weeks: z.array(
      z.object({ week_start: day, records: count, payload_bytes: count }),
    ),
    projection: z
      .object({
        method: z.literal("repeats_recent_weekly_pace"),
        pace_weeks: z.number().int().positive(),
        pace_from: day,
        horizon_weeks: z.number().int().positive(),
        low_weekly_bytes: count,
        typical_weekly_bytes: z.number().nonnegative(),
        high_weekly_bytes: count,
      })
      .nullable(),
    records_table_bytes: count,
    records_heap_bytes: count,
    records_index_bytes: count,
    minutes_table_bytes: count,
  }),
});

export type ServerLoad = z.infer<typeof serverLoadSchema>;
export type BusyMinute = z.infer<typeof busyMinuteSchema>;

/** The server-load window the page asks for; the worker accepts 1 to 366 whole UTC days. */
export const SERVER_LOAD_DAYS = 90;
