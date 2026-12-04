import type { BusyMinute, ServerLoad } from "./admin-analysis-schema";
import {
  bytesWords,
  dayLabel,
  formatCount,
  formatDecimal,
  instantLabel,
  MS_PER_DAY,
  percentWords,
  plural,
} from "./analysis-format";

// What the Server load page says. Every figure is a count of records the server stored, read
// from the per-minute totals ingestion keeps (live_record_minutes); times are the server's
// received_at in UTC. It is volume, not strain: the worker records no request timings,
// rejections, CPU or memory. Payload bytes are pg_column_size sums, an approximation of disk
// use. The only estimate is the storage projection, which repeats recent weekly pace.

export const UNASSIGNED_SENDER = "Unassigned (platform producers)";

/** Days with the most reports that the daily chart labels directly. */
const LABELLED_DAYS = 3;

export type DayColumn = {
  day: string;
  label: string;
  stepEvents: number;
  resourceSamples: number;
  total: number;
  runs: number;
  /** 0 to 1 of the busiest day; 0 for a day with no reports. */
  height: number;
  /** Share of the column that is step events (drawn on top). */
  stepShare: number;
  /** Named on the chart: one of the busiest days. */
  labelled: boolean;
  /** A Monday, which gets an axis label. */
  weekStart: boolean;
  description: string;
};

export type HeatCell = {
  hour: number;
  total: number;
  /** 0 for no reports, else 0.3 to 1 on a square-root scale, so quiet hours stay visible. */
  level: number;
  description: string;
};
export type HeatRow = { day: string; label: string; cells: HeatCell[] };

export type SenderBar = {
  id: string;
  name: string;
  runs: string;
  records: number;
  share: string;
  bytes: string;
  width: number;
  description: string;
};

export type MinuteBar = {
  id: string;
  label: string;
  cause: string;
  records: number;
  width: number;
  timesTypical: string | null;
  batches: string;
  description: string;
};

export type WeightBar = {
  id: string;
  name: string;
  /** "declares 0.25 second sampling", for sentences. */
  phrase: string;
  runs: number;
  stepBytes: number;
  sampleBytes: number;
  total: number;
  stepWidth: number;
  sampleWidth: number;
  description: string;
};

export type StoragePoint = {
  weekStart: string;
  added: number;
  cumulative: number;
};
export type Projection = {
  low: number;
  typical: number;
  high: number;
  lowWeekly: number;
  typicalWeekly: number;
  highWeekly: number;
  weeks: number;
  horizonWeeks: number;
  paceFrom: string;
};

export type LoadView = {
  empty: boolean;
  answer: string;
  figures: { id: string; value: string; label: string; estimate?: boolean }[];
  days: DayColumn[];
  dailyAnswer: string;
  heat: HeatRow[];
  heatAnswer: string;
  senders: SenderBar[];
  sendersAnswer: string;
  minutes: MinuteBar[];
  minutesAnswer: string;
  typicalMinute: number | null;
  weight: WeightBar[];
  storagePoints: StoragePoint[];
  earlierBytes: number;
  storedBytes: number;
  projection: Projection | null;
  storageAnswer: string;
  storageFigures: {
    id: string;
    value: string;
    label: string;
    estimate?: boolean;
  }[];
};

function reportsWords(value: number): string {
  if (value >= 1e6) return `${formatDecimal(value / 1e6, 2)} million reports`;
  return plural(value, "report");
}

function senderName(name: string | null): string {
  return name ?? UNASSIGNED_SENDER;
}

const addDays = (day: string, days: number) =>
  new Date(Date.parse(`${day}T00:00:00Z`) + days * MS_PER_DAY)
    .toISOString()
    .slice(0, 10);

/** Every day from the first one with reports to today, so a silent day shows as a gap. */
export function dayColumns(load: ServerLoad): DayColumn[] {
  if (load.days.length === 0) return [];
  const byDay = new Map(load.days.map((row) => [row.day, row]));
  // The UTC date, like `days`: as_of carries the database session's offset, and its own
  // date part would be a day behind UTC in the evening west of Greenwich.
  const today = new Date(load.as_of).toISOString().slice(0, 10);
  const totals = load.days.map((row) => row.step_events + row.resource_samples);
  const busiest = Math.max(...totals);
  const labelled = new Set(
    [...load.days]
      .sort(
        (a, b) =>
          b.step_events +
            b.resource_samples -
            (a.step_events + a.resource_samples) || a.day.localeCompare(b.day),
      )
      .slice(0, LABELLED_DAYS)
      .map((row) => row.day),
  );
  const columns: DayColumn[] = [];
  for (let day = load.days[0].day; day <= today; day = addDays(day, 1)) {
    const row = byDay.get(day);
    const stepEvents = row?.step_events ?? 0;
    const resourceSamples = row?.resource_samples ?? 0;
    const total = stepEvents + resourceSamples;
    const runs = row?.runs ?? 0;
    columns.push({
      day,
      label: dayLabel(day),
      stepEvents,
      resourceSamples,
      total,
      runs,
      height: busiest > 0 ? total / busiest : 0,
      stepShare: total > 0 ? stepEvents / total : 0,
      labelled: labelled.has(day),
      weekStart: new Date(`${day}T00:00:00Z`).getUTCDay() === 1,
      description:
        total > 0
          ? `On ${dayLabel(day)} the server received ${plural(total, "report")} from ${plural(runs, "run")}: ${formatCount(resourceSamples)} resource samples and ${formatCount(stepEvents)} step events.`
          : `On ${dayLabel(day)} the server received no reports.`,
    });
  }
  return columns;
}

/** One row per day with reports and 24 hourly cells. */
export function heatRows(load: ServerLoad): HeatRow[] {
  const peak = Math.max(
    0,
    ...load.hours.map((cell) => cell.step_events + cell.resource_samples),
  );
  const rows = new Map<string, HeatRow>();
  for (const cell of load.hours) {
    if (!rows.has(cell.day))
      rows.set(cell.day, {
        day: cell.day,
        label: dayLabel(cell.day),
        cells: Array.from({ length: 24 }, (_, hour) => ({
          hour,
          total: 0,
          level: 0,
          description: `${dayLabel(cell.day)}, ${hourRange(hour)} UTC: no reports.`,
        })),
      });
    const total = cell.step_events + cell.resource_samples;
    rows.get(cell.day)!.cells[cell.hour] = {
      hour: cell.hour,
      total,
      level: total > 0 && peak > 0 ? 0.3 + 0.7 * Math.sqrt(total / peak) : 0,
      description: `${dayLabel(cell.day)}, ${hourRange(cell.hour)} UTC: the server received ${plural(total, "report")} (${formatCount(cell.step_events)} step events, ${formatCount(cell.resource_samples)} resource samples).`,
    };
  }
  return [...rows.values()];
}

function hourRange(hour: number): string {
  const hh = String(hour).padStart(2, "0");
  return `${hh}:00 to ${hh}:59`;
}

function shareWords(part: number, whole: number): string {
  return whole > 0 ? percentWords(part / whole) : percentWords(null);
}

export function senderBars(load: ServerLoad): SenderBar[] {
  const total = load.totals.records;
  const most = Math.max(0, ...load.senders.map((sender) => sender.records));
  return load.senders.map((sender) => {
    const name = senderName(sender.name);
    return {
      id: sender.enterprise_id ?? "unassigned",
      name,
      runs: plural(sender.runs_with_records, "run"),
      records: sender.records,
      share: shareWords(sender.records, total),
      bytes: bytesWords(sender.payload_bytes),
      width: most > 0 ? sender.records / most : 0,
      description:
        sender.records > 0
          ? `${name} sent ${plural(sender.records, "report")} from ${plural(sender.runs_with_records, "run")}, ${shareWords(sender.records, total)} of everything received in this period, about ${bytesWords(sender.payload_bytes)} of stored payload.`
          : `${name} sent no reports in this period (${plural(sender.runs_registered, "run")} registered in all).`,
    };
  });
}

function causeWords(minute: BusyMinute): string {
  const named = minute.tasks.map(
    (task) =>
      `${plural(task.runs, "run")} of ${task.task_id ?? "an unnamed task"}`,
  );
  const others = minute.task_count - minute.tasks.length;
  if (others > 0) named.push(`${plural(others, "other task")}`);
  return named.length > 1
    ? `${named.slice(0, -1).join(", ")} and ${named[named.length - 1]}`
    : (named[0] ?? "no task recorded");
}

export function minuteBars(load: ServerLoad): MinuteBar[] {
  const typical = load.totals.typical_minute_records;
  const most = Math.max(
    0,
    ...load.busiest_minutes.map((minute) => minute.records),
  );
  return load.busiest_minutes.map((minute) => {
    const times =
      typical !== null && typical > 0
        ? Math.round(minute.records / typical)
        : null;
    const cause = causeWords(minute);
    return {
      id: minute.minute,
      label: instantLabel(minute.minute),
      cause,
      records: minute.records,
      width: most > 0 ? minute.records / most : 0,
      timesTypical:
        times === null
          ? null
          : `${formatCount(times)} times a typical busy minute`,
      batches: plural(minute.batches, "batch", "batches"),
      description: `In the minute starting ${instantLabel(minute.minute)} the server received ${plural(minute.records, "report")} in ${plural(minute.batches, "batch", "batches")} from ${cause}${times === null ? "" : `, ${formatCount(times)} times a typical busy minute (${formatCount(typical ?? 0)} reports)`}.`,
    };
  });
}

function intervalPhrase(seconds: number | null): string {
  return seconds === null
    ? "declares no sampling interval"
    : // As declared, without rounding: 1.5 and 2 are different groups and must read so.
      `declares ${seconds.toLocaleString("en-US", { maximumSignificantDigits: 6 })} second sampling`;
}

export function weightBars(load: ServerLoad): WeightBar[] {
  const rows = load.weight.map((group) => ({
    group,
    total: group.median_step_payload_bytes + group.median_sample_payload_bytes,
  }));
  const heaviest = Math.max(0, ...rows.map((row) => row.total));
  return rows
    .sort((a, b) => b.total - a.total)
    .map(({ group, total }) => {
      const phrase = intervalPhrase(group.sampling_interval_seconds);
      return {
        id: String(group.sampling_interval_seconds ?? "none"),
        name: `${phrase[0].toUpperCase()}${phrase.slice(1)}`,
        phrase,
        runs: group.runs,
        stepBytes: group.median_step_payload_bytes,
        sampleBytes: group.median_sample_payload_bytes,
        total,
        stepWidth:
          heaviest > 0 ? group.median_step_payload_bytes / heaviest : 0,
        sampleWidth:
          heaviest > 0 ? group.median_sample_payload_bytes / heaviest : 0,
        description: `A typical finished run that ${phrase} (the middle of ${plural(group.runs, "run")}) stored ${formatCount(group.median_step_events)} step events (${bytesWords(group.median_step_payload_bytes)}) and ${formatCount(group.median_resource_samples)} resource samples (${bytesWords(group.median_sample_payload_bytes)}).`,
      };
    });
}

export function storagePoints(load: ServerLoad): StoragePoint[] {
  let cumulative = load.storage.earlier_payload_bytes;
  return load.storage.weeks.map((week) => {
    cumulative += week.payload_bytes;
    return {
      weekStart: week.week_start,
      added: week.payload_bytes,
      cumulative,
    };
  });
}

export function projectionOf(load: ServerLoad): Projection | null {
  const pace = load.storage.projection;
  if (pace === null) return null;
  const stored = load.storage.payload_bytes;
  const weeks = pace.horizon_weeks;
  return {
    low: stored + weeks * pace.low_weekly_bytes,
    typical: stored + weeks * pace.typical_weekly_bytes,
    high: stored + weeks * pace.high_weekly_bytes,
    lowWeekly: pace.low_weekly_bytes,
    typicalWeekly: pace.typical_weekly_bytes,
    highWeekly: pace.high_weekly_bytes,
    weeks: pace.pace_weeks,
    horizonWeeks: weeks,
    paceFrom: pace.pace_from,
  };
}

export function serverLoadView(load: ServerLoad): LoadView {
  const { totals, storage } = load;
  const days = dayColumns(load);
  const heat = heatRows(load);
  const senders = senderBars(load);
  const minutes = minuteBars(load);
  const weight = weightBars(load);
  const projection = projectionOf(load);
  const window = `the last ${plural(load.window.days, "day")}`;
  const unassigned = load.senders.find(
    (sender) => sender.enterprise_id === null,
  );
  const peak = load.busiest_minutes[0];
  const typical = totals.typical_minute_records;
  const activeDays = load.days.length;
  const payload = totals.step_payload_bytes + totals.sample_payload_bytes;
  const top = [...load.senders].sort((a, b) => b.records - a.records)[0];

  const answer =
    totals.records === 0
      ? `The server stored no reports in ${window}.`
      : `The server stored ${reportsWords(totals.records)} on ${plural(activeDays, "day")} in ${window}, ${shareWords(unassigned?.records ?? 0, totals.records)} of them from the unassigned platform producers${
          peak && typical
            ? `; the busiest minute (${instantLabel(peak.minute)}) brought ${formatCount(peak.records)}, ${formatCount(Math.round(peak.records / typical))} times a typical busy minute`
            : ""
        }.`;

  const heaviest = weight[0];
  const lightest = weight[weight.length - 1];
  const storagePayload = storage.payload_bytes;
  // Null when nothing arrived in the window, though older payload may be stored: the share is
  // then said to have no reports behind it, never shown as a dash that reads like a lost value.
  const sampleShare =
    payload > 0 ? totals.sample_payload_bytes / payload : null;
  const storageAnswer =
    storagePayload === 0
      ? "Nothing is stored yet, so there is no telemetry weight to show."
      : sampleShare === null
        ? `No reports arrived in ${window}, so there is no resource-sample share or run weight for it; ${bytesWords(storagePayload)} of payload is stored in all.`
        : `Resource samples are ${percentWords(sampleShare)} of the payload stored in ${window}${
            heaviest && lightest && heaviest !== lightest && lightest.total > 0
              ? `, and a typical run that ${heaviest.phrase} weighs ${bytesWords(heaviest.total)}, ${formatDecimal(heaviest.total / lightest.total, 1)} times one that ${lightest.phrase} (${bytesWords(lightest.total)})`
              : ""
          }; ${bytesWords(storagePayload)} of payload is stored in all.`;

  return {
    empty: totals.records === 0,
    answer,
    figures: [
      {
        id: "reports",
        value: formatCount(totals.records),
        label: `reports received in ${window}`,
      },
      {
        id: "samples",
        value: shareWords(totals.resource_samples, totals.records),
        label: `were resource samples; ${formatCount(totals.step_events)} were step events`,
      },
      {
        id: "batches",
        value: formatCount(totals.batches),
        label: `accepted batches${totals.batches > 0 ? `, ${formatCount(Math.round(totals.records / totals.batches))} reports each on average` : ""}`,
      },
      {
        id: "days",
        value: `${formatCount(activeDays)} of ${formatCount(load.window.days)}`,
        label: "days had any reports at all",
      },
    ],
    days,
    dailyAnswer:
      days.length === 0
        ? `No reports arrived in ${window}.`
        : `${plural(activeDays, "day")} had reports, the busiest ${days.find((day) => day.total === Math.max(...days.map((column) => column.total)))?.label} with ${formatCount(Math.max(...days.map((column) => column.total)))}.`,
    heat,
    heatAnswer:
      heat.length === 0
        ? `No reports arrived in ${window}.`
        : `All ${reportsWords(totals.records)} arrived in ${plural(load.hours.length, "hour")} spread over ${plural(heat.length, "day")}.`,
    senders,
    sendersAnswer:
      totals.records === 0 || !top
        ? "No company or producer sent reports in this period."
        : `${senderName(top.name)} sent ${shareWords(top.records, totals.records)} of the ${reportsWords(totals.records)}.`,
    minutes,
    minutesAnswer:
      peak && typical
        ? `A typical minute with any reports brought ${formatCount(typical)}; the busiest brought ${formatCount(peak.records)}.`
        : "No minute had any reports in this period.",
    typicalMinute: typical,
    weight,
    storagePoints: storagePoints(load),
    earlierBytes: storage.earlier_payload_bytes,
    storedBytes: storagePayload,
    projection,
    storageAnswer,
    storageFigures: [
      {
        id: "payload",
        // In the unit that keeps a small store readable: a fixed unit would print 4 MB as
        // "0.00 gigabytes", a stored amount that reads as nothing.
        value: bytesWords(storagePayload),
        label:
          "of report payloads stored, all time (sum of each payload's stored size)",
      },
      {
        id: "disk",
        value: bytesWords(storage.records_table_bytes),
        label:
          "the records table on disk with its indexes, as PostgreSQL reports it",
      },
      sampleShare === null
        ? {
            id: "sample-bytes",
            value: "No reports",
            label: `in ${window}, so no share of payload bytes to give`,
          }
        : {
            id: "sample-bytes",
            value: percentWords(sampleShare),
            label: `of payload bytes in ${window} are resource samples`,
          },
      ...(projection
        ? [
            {
              id: "pace",
              value: bytesWords(projection.typicalWeekly),
              label: `a typical week adds (estimate, average of the last ${plural(projection.weeks, "complete week")})`,
              estimate: true,
            },
          ]
        : []),
    ],
  };
}
