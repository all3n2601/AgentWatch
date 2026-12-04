// Synthetic platform-admin analysis payloads in the shape of api/openapi/identity.json
// (`GET /v1/admin/analysis/customer-health` and `/server-load`). Every company, task and count
// here is made up for tests; the statuses are scripted as the worker would judge them, not
// computed. Used by the e2e identity fixture and by the web unit tests.

import type {
  CustomerHealth,
  EnterpriseHealth,
  HealthActivity,
  HealthJudgement,
  HealthThresholds,
  ServerLoad,
} from "../../lib/admin-analysis-schema";

const HOUR_MS = 3_600_000;
const DAY_MS = 24 * HOUR_MS;

/** The worker's thresholds (services/worker/src/agentwatch_worker/customer_health.py). */
export const ANALYSIS_THRESHOLDS: HealthThresholds = {
  stuck_days: 2,
  unused_key_days: 7,
  quiet_sign_in_days: 14,
  week_days: 7,
  usual_weeks: 4,
  usual_min_finished_runs: 5,
  failing_min_finished_runs: 3,
  failing_min_points_above: 0.15,
  failing_min_times_usual: 2,
  drop_min_last_week_runs: 5,
  drop_below_share: 0.5,
  run_time_max_runs: 200,
  key_used_update_seconds: 300,
};

const ago = (now: Date, ms: number) =>
  new Date(now.getTime() - ms).toISOString();

type Week = HealthActivity["weeks"][number];
const week = (runs = 0, finished = runs, failed = 0): Week => ({
  runs,
  finished,
  failed,
});

export function healthActivity(
  overrides: Partial<HealthActivity> = {},
): HealthActivity {
  return {
    weeks: [week(), week(), week(), week(), week()],
    total_runs: 0,
    runs_before_this_week: 0,
    first_run_at: null,
    last_run_at: null,
    failed_share: null,
    usual_failed_share: null,
    usual_finished_runs: 0,
    typical_run_seconds: null,
    timed_runs: 0,
    ...overrides,
  };
}

export function judgement(
  rule: string,
  code: HealthJudgement["code"],
  tone: HealthJudgement["tone"],
  flags: HealthJudgement["flags"] = [],
  moreFlaggedKeys = 0,
): HealthJudgement {
  return { rule, code, tone, flags, more_flagged_keys: moreFlaggedKeys };
}

type EnterpriseOverrides = Partial<
  Omit<EnterpriseHealth, "journey" | "people" | "invites" | "keys">
> & {
  journey?: Partial<EnterpriseHealth["journey"]>;
  people?: Partial<EnterpriseHealth["people"]>;
  invites?: Partial<EnterpriseHealth["invites"]>;
  keys?: Partial<EnterpriseHealth["keys"]>;
};

export function enterpriseHealth(
  n: number,
  name: string,
  createdAt: string,
  overrides: EnterpriseOverrides = {},
): EnterpriseHealth {
  const { journey, people, invites, keys, ...rest } = overrides;
  return {
    enterprise_id: `00000000-0000-4000-8000-0009${String(n).padStart(8, "0")}`,
    name,
    slug: name.toLowerCase().replace(/[^a-z0-9]+/g, "-"),
    status: "active",
    created_at: createdAt,
    journey: {
      created_at: createdAt,
      first_invited_at: null,
      first_accepted_at: null,
      first_key_at: null,
      first_run_at: null,
      runs_every_week: false,
      ...journey,
    },
    people: {
      active: 0,
      deactivated: 0,
      signed_in_this_week: 0,
      last_sign_in_at: null,
      ...people,
    },
    invites: { open: 0, oldest_open_at: null, ...invites },
    keys: {
      active: 0,
      revoked: 0,
      used_this_week: 0,
      first_active_at: null,
      last_used_at: null,
      ...keys,
    },
    activity: healthActivity(),
    judgement: judgement("R2", "just_created", "wait"),
    ...rest,
  };
}

/**
 * Five companies, one per kind of outcome: stuck before a first run (R6), failing more than
 * usual (R8), healthy with a key risk (F), new (R10) and invited and waiting (R3).
 */
export function scriptedCustomerHealth(now = new Date()): CustomerHealth {
  const t = (ms: number) => ago(now, ms);
  return {
    as_of: now.toISOString(),
    run_times_available: true,
    thresholds: ANALYSIS_THRESHOLDS,
    enterprises: [
      enterpriseHealth(1, "Birch Labs", t(10 * DAY_MS), {
        journey: {
          first_invited_at: t(10 * DAY_MS - HOUR_MS),
          first_accepted_at: t(9 * DAY_MS),
          first_key_at: t(5 * DAY_MS),
        },
        people: {
          active: 1,
          signed_in_this_week: 1,
          last_sign_in_at: t(DAY_MS),
        },
        keys: { active: 1, first_active_at: t(5 * DAY_MS) },
        judgement: judgement("R6", "stuck_before_first_run", "help"),
      }),
      enterpriseHealth(2, "Cedar Works", t(60 * DAY_MS), {
        journey: {
          first_invited_at: t(59 * DAY_MS),
          first_accepted_at: t(59 * DAY_MS - HOUR_MS),
          first_key_at: t(58 * DAY_MS),
          first_run_at: t(57 * DAY_MS),
          runs_every_week: true,
        },
        people: {
          active: 3,
          signed_in_this_week: 2,
          last_sign_in_at: t(HOUR_MS),
        },
        keys: {
          active: 2,
          used_this_week: 2,
          first_active_at: t(58 * DAY_MS),
          last_used_at: t(HOUR_MS),
        },
        activity: healthActivity({
          weeks: [
            week(20, 20, 9),
            week(22, 22, 1),
            week(25, 25, 1),
            week(18, 18, 0),
            week(21, 21, 1),
          ],
          total_runs: 140,
          runs_before_this_week: 120,
          first_run_at: t(57 * DAY_MS),
          last_run_at: t(HOUR_MS),
          failed_share: 0.45,
          usual_failed_share: 3 / 86,
          usual_finished_runs: 86,
          typical_run_seconds: 12.5,
          timed_runs: 11,
        }),
        judgement: judgement("R8", "failing_more_than_usual", "help"),
      }),
      enterpriseHealth(3, "Delta Analytics", t(30 * DAY_MS), {
        journey: {
          first_invited_at: t(30 * DAY_MS - HOUR_MS),
          first_accepted_at: t(29 * DAY_MS),
          first_key_at: t(28 * DAY_MS),
          first_run_at: t(27 * DAY_MS),
          runs_every_week: true,
        },
        people: {
          active: 2,
          deactivated: 1,
          signed_in_this_week: 1,
          last_sign_in_at: t(2 * DAY_MS),
        },
        keys: {
          active: 2,
          used_this_week: 1,
          first_active_at: t(28 * DAY_MS),
          last_used_at: t(3 * HOUR_MS),
        },
        activity: healthActivity({
          weeks: [
            week(9, 9, 0),
            week(8, 8, 1),
            week(7, 7, 0),
            week(10, 10, 0),
            week(6, 6, 0),
          ],
          total_runs: 45,
          runs_before_this_week: 36,
          first_run_at: t(27 * DAY_MS),
          last_run_at: t(3 * HOUR_MS),
          failed_share: 0,
          usual_failed_share: 1 / 31,
          usual_finished_runs: 31,
          typical_run_seconds: 4.2,
          timed_runs: 9,
        }),
        judgement: judgement("F", "healthy_key_risk", "watch", [
          {
            code: "key_creator_deactivated",
            key_name: "ci runner",
            since: t(3 * HOUR_MS),
          },
        ]),
      }),
      enterpriseHealth(4, "Elm Street AI", t(4 * DAY_MS), {
        journey: {
          first_invited_at: t(4 * DAY_MS - HOUR_MS),
          first_accepted_at: t(4 * DAY_MS - 2 * HOUR_MS),
          first_key_at: t(3 * DAY_MS),
          first_run_at: t(2 * DAY_MS),
        },
        people: {
          active: 1,
          signed_in_this_week: 1,
          last_sign_in_at: t(DAY_MS),
        },
        keys: {
          active: 1,
          used_this_week: 1,
          first_active_at: t(3 * DAY_MS),
          last_used_at: t(DAY_MS),
        },
        activity: healthActivity({
          weeks: [week(4, 4, 0), week(), week(), week(), week()],
          total_runs: 4,
          first_run_at: t(2 * DAY_MS),
          last_run_at: t(DAY_MS),
          failed_share: 0,
          typical_run_seconds: 0.8,
          timed_runs: 4,
        }),
        judgement: judgement("R10", "new", "watch"),
      }),
      enterpriseHealth(5, "Fir Partners", t(DAY_MS), {
        journey: { first_invited_at: t(20 * HOUR_MS) },
        invites: { open: 1, oldest_open_at: t(20 * HOUR_MS) },
        judgement: judgement("R3", "invited_waiting", "wait"),
      }),
    ],
    unassigned: {
      activity: healthActivity({
        weeks: [week(30, 30, 1), week(28, 28, 1), week(), week(), week()],
        total_runs: 58,
        runs_before_this_week: 28,
        first_run_at: t(13 * DAY_MS),
        last_run_at: t(2 * HOUR_MS),
        failed_share: 1 / 30,
        usual_failed_share: 1 / 28,
        usual_finished_runs: 28,
        typical_run_seconds: 30,
        timed_runs: 30,
      }),
      judgement: judgement("R11", "healthy", "ok"),
    },
  };
}

/**
 * The scripted companies when the worker's run-time statement ran out of time: every typical
 * run time is unknown and every other figure is as scripted.
 */
export function customerHealthWithoutRunTimes(
  now = new Date(),
): CustomerHealth {
  const health = scriptedCustomerHealth(now);
  for (const activity of [
    ...health.enterprises.map((row) => row.activity),
    health.unassigned.activity,
  ]) {
    activity.typical_run_seconds = null;
    activity.timed_runs = 0;
  }
  return { ...health, run_times_available: false };
}

/** No company and no run with no company: a real, successful empty result. */
export function emptyCustomerHealth(now = new Date()): CustomerHealth {
  return {
    as_of: now.toISOString(),
    run_times_available: true,
    thresholds: ANALYSIS_THRESHOLDS,
    enterprises: [],
    unassigned: {
      activity: healthActivity(),
      judgement: judgement("R7", "inactive", "wait"),
    },
  };
}

const dayOf = (date: Date) => date.toISOString().slice(0, 10);
const minuteOf = (date: Date) => {
  const copy = new Date(date);
  copy.setUTCSeconds(0, 0);
  return copy.toISOString();
};
const weekStartOf = (date: Date) => {
  const start = new Date(`${dayOf(date)}T00:00:00Z`);
  start.setUTCDate(start.getUTCDate() - ((start.getUTCDay() + 6) % 7));
  return start;
};

/**
 * Reports on three days in the last week: a burst two days ago from one task, quieter days
 * either side, from one company and the unassigned producers.
 */
export function scriptedServerLoad(now = new Date(), days = 90): ServerLoad {
  const dayStart = new Date(`${dayOf(now)}T00:00:00Z`);
  const at = (daysAgo: number, hour: number, minute = 0) =>
    new Date(
      dayStart.getTime() - daysAgo * DAY_MS + hour * HOUR_MS + minute * 60_000,
    );
  const burst = at(2, 21, 20);
  const thisWeek = weekStartOf(now);
  const weekStart = (weeksAgo: number) =>
    dayOf(new Date(thisWeek.getTime() - weeksAgo * 7 * DAY_MS));
  return {
    as_of: now.toISOString(),
    window: {
      days,
      start: new Date(dayStart.getTime() - (days - 1) * DAY_MS).toISOString(),
    },
    totals: {
      records: 120_000,
      step_events: 12_000,
      resource_samples: 108_000,
      step_payload_bytes: 12_000_000,
      sample_payload_bytes: 88_000_000,
      batches: 4_000,
      runs_with_records: 60,
      runs_registered: 64,
      first_minute: minuteOf(at(6, 9)),
      last_minute: minuteOf(at(0, 1)),
      active_minutes: 50,
      typical_minute_records: 1_000,
    },
    days: [
      {
        day: dayOf(at(6, 0)),
        step_events: 2_000,
        resource_samples: 18_000,
        runs: 10,
      },
      {
        day: dayOf(at(2, 0)),
        step_events: 9_000,
        resource_samples: 81_000,
        runs: 40,
      },
      {
        day: dayOf(at(0, 0)),
        step_events: 1_000,
        resource_samples: 9_000,
        runs: 10,
      },
    ],
    hours: [
      {
        day: dayOf(at(6, 0)),
        hour: 9,
        step_events: 2_000,
        resource_samples: 18_000,
      },
      {
        day: dayOf(at(2, 0)),
        hour: 21,
        step_events: 9_000,
        resource_samples: 81_000,
      },
      {
        day: dayOf(at(0, 0)),
        hour: 1,
        step_events: 1_000,
        resource_samples: 9_000,
      },
    ],
    busiest_minutes: [
      {
        minute: burst.toISOString(),
        records: 30_000,
        batches: 300,
        runs: 20,
        tasks: [
          { task_id: "synthetic-sweep-a", runs: 12, records: 18_000 },
          { task_id: "synthetic-sweep-b", runs: 8, records: 12_000 },
        ],
        task_count: 2,
      },
      {
        minute: at(6, 9, 5).toISOString(),
        records: 4_000,
        batches: 80,
        runs: 6,
        tasks: [{ task_id: "synthetic-sweep-a", runs: 6, records: 4_000 }],
        task_count: 1,
      },
    ],
    senders: [
      {
        enterprise_id: null,
        name: null,
        runs_registered: 54,
        runs_with_records: 50,
        records: 110_000,
        payload_bytes: 92_000_000,
      },
      {
        enterprise_id: "00000000-0000-4000-8000-000900000002",
        name: "Cedar Works",
        runs_registered: 10,
        runs_with_records: 10,
        records: 10_000,
        payload_bytes: 8_000_000,
      },
    ],
    weight: [
      {
        sampling_interval_seconds: 0.25,
        runs: 40,
        median_step_events: 200,
        median_resource_samples: 2_000,
        median_step_payload_bytes: 25_000,
        median_sample_payload_bytes: 275_000,
      },
      {
        sampling_interval_seconds: null,
        runs: 20,
        median_step_events: 200,
        median_resource_samples: 300,
        median_step_payload_bytes: 25_000,
        median_sample_payload_bytes: 45_000,
      },
    ],
    storage: {
      payload_bytes: 400_000_000,
      earlier_payload_bytes: 0,
      weeks: [
        {
          week_start: weekStart(3),
          records: 100_000,
          payload_bytes: 90_000_000,
        },
        {
          week_start: weekStart(2),
          records: 140_000,
          payload_bytes: 120_000_000,
        },
        {
          week_start: weekStart(1),
          records: 100_000,
          payload_bytes: 90_000_000,
        },
        {
          week_start: weekStart(0),
          records: 120_000,
          payload_bytes: 100_000_000,
        },
      ],
      projection: {
        method: "repeats_recent_weekly_pace",
        pace_weeks: 3,
        pace_from: weekStart(3),
        horizon_weeks: 4,
        low_weekly_bytes: 90_000_000,
        typical_weekly_bytes: 100_000_000,
        high_weekly_bytes: 120_000_000,
      },
      records_table_bytes: 900_000_000,
      records_heap_bytes: 700_000_000,
      records_index_bytes: 200_000_000,
      minutes_table_bytes: 100_000,
    },
  };
}

/** Nothing received and nothing stored. */
export function emptyServerLoad(now = new Date(), days = 90): ServerLoad {
  const dayStart = new Date(`${dayOf(now)}T00:00:00Z`);
  return {
    as_of: now.toISOString(),
    window: {
      days,
      start: new Date(dayStart.getTime() - (days - 1) * DAY_MS).toISOString(),
    },
    totals: {
      records: 0,
      step_events: 0,
      resource_samples: 0,
      step_payload_bytes: 0,
      sample_payload_bytes: 0,
      batches: 0,
      runs_with_records: 0,
      runs_registered: 0,
      first_minute: null,
      last_minute: null,
      active_minutes: 0,
      typical_minute_records: null,
    },
    days: [],
    hours: [],
    busiest_minutes: [],
    senders: [],
    weight: [],
    storage: {
      payload_bytes: 0,
      earlier_payload_bytes: 0,
      weeks: [],
      projection: null,
      records_table_bytes: 16_384,
      records_heap_bytes: 0,
      records_index_bytes: 16_384,
      minutes_table_bytes: 8_192,
    },
  };
}
