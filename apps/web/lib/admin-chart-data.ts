import type { CustomerHealth } from "./admin-analysis-schema";
import type { ServerLoad } from "./admin-analysis-schema";
import { MS_PER_DAY, MS_PER_HOUR, dayLabel } from "./analysis-format";

// The numbers behind the extra charts on the platform-admin pages, each a pure function of rows
// the page already holds. A chart plots these and nothing else: a missing reading stays out of a
// bucket instead of being counted as zero, and "never" is its own bucket.

export type LabelledValue = { label: string; value: number };

const MS_PER_WEEK = 7 * MS_PER_DAY;

/** "Dec 4" labels for the weeks ending at `asOf`, oldest first (the weeks `weeklyCounts` counts). */
export function weekEndingLabels(asOf: string, weekCount: number): string[] {
  const asOfMs = Date.parse(asOf);
  return Array.from({ length: weekCount }, (_, index) =>
    dayLabel(
      new Date(asOfMs - (weekCount - 1 - index) * MS_PER_WEEK).toISOString(),
    ),
  );
}

export function labelled(
  labels: readonly string[],
  values: readonly number[],
): LabelledValue[] {
  return labels.map((label, index) => ({ label, value: values[index] ?? 0 }));
}

/** How long ago something happened, in the bucket's own words. */
type AgeBucket = { label: string; fromDays: number };

/**
 * Counts durations in days into buckets, the shortest first; a null duration is counted under
 * `neverLabel`, and a duration that is not a number is left out of every bucket.
 */
function bucketDays(
  days: readonly (number | null)[],
  buckets: readonly AgeBucket[],
  neverLabel: string,
): LabelledValue[] {
  const counts = buckets.map(() => 0);
  let never = 0;
  for (const value of days) {
    if (value === null) {
      never += 1;
      continue;
    }
    if (!Number.isFinite(value)) continue;
    let index = buckets.length - 1;
    while (index > 0 && value < buckets[index].fromDays) index -= 1;
    counts[index] += 1;
  }
  return [
    ...buckets.map((bucket, index) => ({
      label: bucket.label,
      value: counts[index],
    })),
    { label: neverLabel, value: never },
  ];
}

/** Counts instants by how long before `asOf` they were; a time after `asOf` counts as today. */
function ageBuckets(
  instants: readonly (string | null)[],
  asOf: string,
  buckets: readonly AgeBucket[],
  neverLabel: string,
): LabelledValue[] {
  const asOfMs = Date.parse(asOf);
  return bucketDays(
    instants.map((instant) =>
      instant === null
        ? null
        : Math.max(0, asOfMs - Date.parse(instant)) / MS_PER_DAY,
    ),
    buckets,
    neverLabel,
  );
}

const RECENCY: readonly AgeBucket[] = [
  { label: "Today", fromDays: 0 },
  { label: "1 to 6 days ago", fromDays: 1 },
  { label: "7 to 29 days ago", fromDays: 7 },
  { label: "30+ days ago", fromDays: 30 },
];

/** When each enterprise last recorded a run. */
export function recencyBuckets(
  rows: readonly { lastRunAt: string | null }[],
  asOf: string,
): LabelledValue[] {
  return ageBuckets(
    rows.map((row) => row.lastRunAt),
    asOf,
    RECENCY,
    "Never recorded",
  );
}

/** When each active key was last used; revoked keys are not counted. */
export function keyUsageBuckets(
  rows: readonly { revoked: boolean; lastUsedAt: string | null }[],
  asOf: string,
): LabelledValue[] {
  return ageBuckets(
    rows.filter((row) => !row.revoked).map((row) => row.lastUsedAt),
    asOf,
    RECENCY,
    "Never used",
  );
}

/** The enterprises with the most users, most first; a platform admin has no enterprise. */
export function usersPerEnterprise(
  rows: readonly { enterpriseId: string | null; enterpriseName: string }[],
  limit = 8,
): LabelledValue[] {
  const counts = new Map<string, LabelledValue>();
  for (const row of rows) {
    if (row.enterpriseId === null) continue;
    const entry = counts.get(row.enterpriseId) ?? {
      label: row.enterpriseName,
      value: 0,
    };
    entry.value += 1;
    counts.set(row.enterpriseId, entry);
  }
  return [...counts.values()]
    .sort(
      (a, b) =>
        b.value - a.value ||
        a.label.localeCompare(b.label, "en", { sensitivity: "base" }),
    )
    .slice(0, limit);
}

/** Enterprises that recorded at least one run in each of the worker's five weeks, oldest first. */
export function companiesRecordingPerWeek(
  health: CustomerHealth,
): LabelledValue[] {
  const weekCount = health.unassigned.activity.weeks.length;
  const labels = weekEndingLabels(health.as_of, weekCount).map(
    (label) => `Week ending ${label}`,
  );
  return labels.map((label, index) => ({
    label,
    value: health.enterprises.filter(
      (row) => row.activity.weeks[weekCount - 1 - index].runs > 0,
    ).length,
  }));
}

const FIRST_RUN: readonly AgeBucket[] = [
  { label: "Same day", fromDays: 0 },
  { label: "1 to 3 days", fromDays: 1 },
  { label: "4 to 7 days", fromDays: 4 },
  { label: "8 to 14 days", fromDays: 8 },
  { label: "15+ days", fromDays: 15 },
];

/**
 * How long each enterprise took from being created to its first run. An enterprise with no run
 * yet is "No run yet", not a long wait: the clock is still running.
 */
export function timeToFirstRun(health: CustomerHealth): LabelledValue[] {
  return bucketDays(
    health.enterprises.map(({ journey }) =>
      journey.first_run_at === null
        ? null
        : Math.max(
            0,
            Date.parse(journey.first_run_at) - Date.parse(journey.created_at),
          ) / MS_PER_DAY,
    ),
    FIRST_RUN,
    "No run yet",
  );
}

export type HourlyVolume = {
  /** [UTC hour start in ms, records stored in that hour], oldest first, zero hours included. */
  points: [number, number][];
  total: number;
  peak: { at: number; records: number } | null;
  hours: number;
};

/** Records stored per hour for the last `hours` whole UTC hours ending at the hour of `as_of`. */
export function hourlyVolume(load: ServerLoad, hours = 168): HourlyVolume {
  const asOfMs = Date.parse(load.as_of);
  const lastHour = Math.floor(asOfMs / MS_PER_HOUR) * MS_PER_HOUR;
  const byHour = new Map<number, number>();
  for (const cell of load.hours) {
    const start = Date.parse(`${cell.day}T00:00:00Z`) + cell.hour * MS_PER_HOUR;
    byHour.set(start, cell.step_events + cell.resource_samples);
  }
  const points: [number, number][] = Array.from(
    { length: hours },
    (_, index) => {
      const start = lastHour - (hours - 1 - index) * MS_PER_HOUR;
      return [start, byHour.get(start) ?? 0];
    },
  );
  const total = points.reduce((sum, [, records]) => sum + records, 0);
  const busiest = points.reduce<[number, number] | null>(
    (best, point) =>
      point[1] > 0 && (!best || point[1] > best[1]) ? point : best,
    null,
  );
  return {
    points,
    total,
    peak: busiest ? { at: busiest[0], records: busiest[1] } : null,
    hours,
  };
}

/** The enterprises with the most declared GPUs, most first; one that declared none is left out. */
export function gpusByEnterprise(
  rows: readonly { name: string; declaredGpuCount: number | null }[],
  limit = 8,
): LabelledValue[] {
  return rows
    .flatMap((row) =>
      row.declaredGpuCount === null || row.declaredGpuCount <= 0
        ? []
        : [{ label: row.name, value: row.declaredGpuCount }],
    )
    .sort(
      (a, b) =>
        b.value - a.value ||
        a.label.localeCompare(b.label, "en", { sensitivity: "base" }),
    )
    .slice(0, limit);
}
