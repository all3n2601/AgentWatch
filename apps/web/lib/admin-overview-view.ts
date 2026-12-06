import type { Route } from "next";
import type {
  CustomerHealth,
  EnterpriseHealth,
  HealthTone,
} from "./admin-analysis-schema";
import { MS_PER_DAY, dayLabel } from "./analysis-format";
import { healthView } from "./customer-health-view";

// What the platform-admin Overview shows, derived from the Customer health analysis alone
// (`GET /v1/admin/analysis/customer-health`). The worker judges each company's status; this
// module only sums and orders what it reported. Weeks are the worker's `week_days` ending at
// `as_of`, newest first in the wire shape and oldest first here, so a chart reads left to right.

/** Enterprises the page lists under "Needs attention" at most. */
export const ATTENTION_LIMIT = 5;
/** Busiest enterprises drawn as their own series; the rest are grouped as "Other". */
export const CHART_SERIES_LIMIT = 4;

export type OverviewSummary = {
  runsThisWeek: number;
  runsLastWeek: number;
  /** Percent change against last week; null when last week had no run (no baseline). */
  runsChangePercent: number | null;
  enterpriseCount: number;
  /** Enterprises per health tone, as the worker judged them. */
  tones: Record<HealthTone, number>;
  suspended: number;
  activeUsers: number;
  openInvites: number;
  /** Enterprises whose tone is "help". */
  needHelp: number;
  /** Enterprises that recorded at least one run this week. */
  recordingThisWeek: number;
  /** Runs per week summed over enterprises, oldest first. */
  weeklyTotals: number[];
  /** Unassigned producers' runs this week; never added into the enterprise totals above. */
  unassignedRunsThisWeek: number;
};

export type AttentionItem = {
  id: string;
  name: string;
  href: Route;
  tone: HealthTone;
  /** The worker's status, in words. */
  status: string;
  /** The reason the Customer health view already writes. */
  why: string;
};

export type WeeklySeries = {
  /** Enterprise id, or "other". */
  id: string;
  name: string;
  /** Runs per week, oldest first; length equals `WeeklyRuns.weekLabels`. */
  weeks: number[];
  total: number;
  /** Share of all enterprise runs in the window; null when the window has none. */
  share: number | null;
};

export type WeeklyRuns = {
  /** One label per week, oldest first, for example "Week ending 4 Dec". */
  weekLabels: string[];
  weekDays: number;
  series: WeeklySeries[];
  totalRuns: number;
};

export type OverviewView = {
  asOf: string;
  summary: OverviewSummary;
  attention: AttentionItem[];
  weekly: WeeklyRuns;
  unassigned: { totalRuns: number; runsThisWeek: number };
};

/** Id and name of the series that groups every enterprise outside the busiest ones. */
const OTHER_SERIES = { id: "other", name: "Other" } as const;

/** The worker's weeks are newest first and always five; the view reads them oldest first. */
const oldestFirst = (row: EnterpriseHealth) =>
  row.activity.weeks.map((week) => week.runs).reverse();

const sum = (values: readonly number[]) =>
  values.reduce((total, value) => total + value, 0);

/** Runs per week summed over enterprises, oldest first. */
function weekTotalsOf(health: CustomerHealth): number[] {
  const weekCount = health.unassigned.activity.weeks.length;
  return Array.from({ length: weekCount }, (_, index) =>
    sum(
      health.enterprises.map(
        (row) => row.activity.weeks[weekCount - 1 - index].runs,
      ),
    ),
  );
}

function summaryOf(
  health: CustomerHealth,
  tones: Record<HealthTone, number>,
): OverviewSummary {
  const runsThisWeek = sum(
    health.enterprises.map((row) => row.activity.weeks[0].runs),
  );
  const runsLastWeek = sum(
    health.enterprises.map((row) => row.activity.weeks[1].runs),
  );
  return {
    runsThisWeek,
    runsLastWeek,
    runsChangePercent:
      runsLastWeek === 0
        ? null
        : ((runsThisWeek - runsLastWeek) / runsLastWeek) * 100,
    enterpriseCount: health.enterprises.length,
    tones,
    suspended: health.enterprises.filter(
      (row) => row.judgement.code === "suspended",
    ).length,
    activeUsers: sum(health.enterprises.map((row) => row.people.active)),
    openInvites: sum(health.enterprises.map((row) => row.invites.open)),
    needHelp: tones.help,
    recordingThisWeek: health.enterprises.filter(
      (row) => row.activity.weeks[0].runs > 0,
    ).length,
    weeklyTotals: weekTotalsOf(health),
    unassignedRunsThisWeek: health.unassigned.activity.weeks[0].runs,
  };
}

/** Week labels, oldest first, each week ending `week_days` earlier than the next (UTC days). */
function weekLabelsOf(asOf: string, weekDays: number, weekCount: number) {
  const asOfMs = new Date(asOf).getTime();
  return Array.from({ length: weekCount }, (_, index) => {
    const weeksBack = weekCount - 1 - index;
    const end = new Date(asOfMs - weeksBack * weekDays * MS_PER_DAY);
    return `Week ending ${dayLabel(end.toISOString())}`;
  });
}

function weeklyOf(health: CustomerHealth): WeeklyRuns {
  const weekDays = health.thresholds.week_days;
  const ranked = health.enterprises
    .map((row) => {
      const weeks = oldestFirst(row);
      return {
        id: row.enterprise_id,
        name: row.name,
        weeks,
        total: sum(weeks),
      };
    })
    .sort(
      (a, b) =>
        b.total - a.total ||
        a.name.localeCompare(b.name, "en", { sensitivity: "base" }) ||
        a.id.localeCompare(b.id),
    );
  const weekCount =
    ranked[0]?.weeks.length ?? health.unassigned.activity.weeks.length;
  const totalRuns = sum(ranked.map((row) => row.total));
  const withShare = (row: Omit<WeeklySeries, "share">): WeeklySeries => ({
    ...row,
    share: totalRuns === 0 ? null : row.total / totalRuns,
  });
  const top = ranked.slice(0, CHART_SERIES_LIMIT).map(withShare);
  const rest = ranked.slice(CHART_SERIES_LIMIT);
  const series =
    rest.length === 0
      ? top
      : [
          ...top,
          withShare({
            ...OTHER_SERIES,
            weeks: Array.from({ length: weekCount }, (_, index) =>
              sum(rest.map((row) => row.weeks[index])),
            ),
            total: sum(rest.map((row) => row.total)),
          }),
        ];
  return {
    weekLabels: weekLabelsOf(health.as_of, weekDays, weekCount),
    weekDays,
    series,
    totalRuns,
  };
}

export function overviewView(health: CustomerHealth): OverviewView {
  const view = healthView(health);
  // `healthView` already orders rows worst tone first, then by name, so the attention list
  // is its leading "help" and "watch" rows.
  const attention = view.rows
    .filter((row) => row.tone === "help" || row.tone === "watch")
    .slice(0, ATTENTION_LIMIT)
    .map((row): AttentionItem => ({
      id: row.id,
      name: row.name,
      href: row.href,
      tone: row.tone,
      status: row.status,
      why: row.advice.why,
    }));
  const { activity } = health.unassigned;
  return {
    asOf: health.as_of,
    summary: summaryOf(health, view.counts),
    attention,
    weekly: weeklyOf(health),
    unassigned: {
      totalRuns: activity.total_runs,
      runsThisWeek: activity.weeks[0].runs,
    },
  };
}
