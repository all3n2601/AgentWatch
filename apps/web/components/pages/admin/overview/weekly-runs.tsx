import { GlassPanel, PanelHeader } from "@/components/ui/glass-panel";
import { EmptyState } from "@/components/widgets/state-views";
import type { WeeklyRuns, WeeklySeries } from "@/lib/admin-overview-view";
import { formatCount, percentWords, plural } from "@/lib/analysis-format";
import { StackTableRegion } from "../analysis/analysis-parts";
import { WeeklyRunsEChart } from "./overview-charts";

// Stacked columns, one per week, one segment per enterprise, beside each enterprise's share of
// the runs. Every number is also in the table under "Show the numbers", so nothing is readable
// only by pointing at a bar.

/** Existing chart colour tokens (app/globals.css), in series order. */
const SERIES_COLOURS = [
  "var(--series-emerald)",
  "var(--series-sky)",
  "var(--series-violet)",
  "var(--series-amber)",
] as const;
/** "Other" is the grouped remainder, so it takes the neutral slate. */
const OTHER_COLOUR = "var(--series-slate)";
const OTHER_ID = "other";

function colourOf(series: WeeklySeries, index: number): string {
  return series.id === OTHER_ID
    ? OTHER_COLOUR
    : SERIES_COLOURS[index % SERIES_COLOURS.length];
}

function ColourDot({ colour }: { colour: string }) {
  return (
    <i
      aria-hidden
      className="inline-block size-2.5 shrink-0 rounded-full"
      style={{ background: colour }}
    />
  );
}

function WeeklyTable({ weekly }: { weekly: WeeklyRuns }) {
  return (
    <StackTableRegion label="Runs per week by enterprise table">
      <table className="aw-stack-table w-full text-left text-[13px]">
        <caption className="sr-only">
          Runs per week by enterprise, with each enterprise&apos;s share of the{" "}
          {plural(weekly.totalRuns, "run")} in these weeks
        </caption>
        <thead>
          <tr>
            <th scope="col">Enterprise</th>
            {weekly.weekLabels.map((label) => (
              <th key={label} scope="col">
                {label}
              </th>
            ))}
            <th scope="col">Total</th>
            <th scope="col">Share</th>
          </tr>
        </thead>
        <tbody>
          {weekly.series.map((series, index) => (
            <tr key={series.id}>
              <th scope="row" data-label="Enterprise">
                <span className="inline-flex items-center gap-1.5 font-semibold text-ink [overflow-wrap:anywhere]">
                  <ColourDot colour={colourOf(series, index)} />
                  {series.name}
                </span>
              </th>
              {weekly.weekLabels.map((label, week) => (
                <td key={label} data-label={label} className="tabular-nums">
                  {formatCount(series.weeks[week])}
                </td>
              ))}
              <td data-label="Total" className="font-semibold tabular-nums">
                {formatCount(series.total)}
              </td>
              <td data-label="Share" className="tabular-nums">
                {percentWords(series.share)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </StackTableRegion>
  );
}

function NoRuns({ weekly }: { weekly: WeeklyRuns }) {
  return (
    <EmptyState
      title="No runs in these weeks"
      detail={`No enterprise recorded a run in the last ${plural(weekly.weekLabels.length, "week")}.`}
      className="py-6"
    />
  );
}

/** Runs per week by enterprise: the stacked chart, with the table of every value under it. */
export function WeeklyRunsChart({
  weekly,
  children,
}: {
  weekly: WeeklyRuns | null;
  /** Stands in for the chart when the analysis could not be read. */
  children?: React.ReactNode;
}) {
  const empty =
    weekly && (weekly.series.length === 0 || weekly.totalRuns === 0);
  return (
    <GlassPanel
      as="section"
      aria-labelledby="overview-weekly-heading"
      className="aw-rise min-w-0"
    >
      <PanelHeader
        compact
        title="Runs per week by enterprise"
        titleId="overview-weekly-heading"
      />
      {children ??
        (weekly &&
          (empty ? (
            <NoRuns weekly={weekly} />
          ) : (
            <div className="space-y-3">
              <WeeklyRunsEChart weekly={weekly} />
              <p className="text-[13px] text-ink-muted">
                A week is {plural(weekly.weekDays, "day")} ending at the time of
                the analysis, so each bar covers the same length of time. The
                four busiest enterprises are shown; the rest are grouped as
                Other.
              </p>
              <details className="group">
                <summary className="cursor-pointer text-sm font-medium text-ink underline underline-offset-2">
                  Show the numbers
                </summary>
                <div className="mt-3">
                  <WeeklyTable weekly={weekly} />
                </div>
              </details>
            </div>
          )))}
    </GlassPanel>
  );
}

/** Each enterprise's share of the runs in the window, as a bar and a percentage. */
export function ShareOfRuns({
  weekly,
  children,
}: {
  weekly: WeeklyRuns | null;
  /** Stands in for the shares when the analysis could not be read. */
  children?: React.ReactNode;
}) {
  const empty =
    weekly && (weekly.series.length === 0 || weekly.totalRuns === 0);
  // A share of exactly 0 is listed in one sentence instead of a bar; a share that could not be
  // worked out (null) is not zero, so it keeps its row. The index keeps each colour as drawn.
  const rows = (weekly?.series ?? []).map((series, index) => ({
    series,
    index,
  }));
  const quiet = rows.filter(({ series }) => series.share === 0);
  const shown = rows.filter(({ series }) => series.share !== 0);
  return (
    <GlassPanel
      as="section"
      aria-labelledby="overview-share-heading"
      className="aw-rise min-w-0"
    >
      <PanelHeader
        compact
        title="Share of runs"
        titleId="overview-share-heading"
      />
      {children ??
        (weekly &&
          (empty ? (
            <NoRuns weekly={weekly} />
          ) : (
            <>
              <ul className="space-y-3">
                {shown.map(({ series, index }) => (
                  <li key={series.id}>
                    <div className="flex items-baseline justify-between gap-2 text-sm text-ink">
                      <span className="min-w-0 [overflow-wrap:anywhere]">
                        {series.name}
                      </span>
                      <span className="font-semibold tabular-nums">
                        {percentWords(series.share)}
                      </span>
                    </div>
                    <div
                      aria-hidden
                      className="mt-1 h-1.5 rounded-full bg-line"
                    >
                      <div
                        className="h-full rounded-full"
                        style={{
                          width: `${(series.share ?? 0) * 100}%`,
                          background: colourOf(series, index),
                        }}
                      />
                    </div>
                  </li>
                ))}
              </ul>
              {quiet.length > 0 && (
                <p className="mt-3 text-[13px] text-ink-muted">
                  {listNames(quiet.map(({ series }) => series.name))} recorded
                  no runs in these weeks.
                </p>
              )}
              <p className="mt-3 text-[13px] text-ink-muted">
                Share of the runs recorded in these weeks. It says where runs
                came from, not how they ended.
              </p>
            </>
          )))}
    </GlassPanel>
  );
}

/** "A", "A and B", "A, B and C". */
function listNames(names: readonly string[]): string {
  if (names.length <= 1) return names.join("");
  return `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}
