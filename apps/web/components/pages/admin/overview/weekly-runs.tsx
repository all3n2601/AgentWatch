import type { CSSProperties } from "react";
import { GlassPanel, PanelHeader } from "@/components/ui/glass-panel";
import { EmptyState } from "@/components/widgets/state-views";
import type { WeeklyRuns, WeeklySeries } from "@/lib/admin-overview-view";
import { formatCount, percentWords, plural } from "@/lib/analysis-format";
import { niceStep } from "@/lib/storage-chart";
import { StackTableRegion } from "../analysis/analysis-parts";

// Stacked columns, one per week, one segment per enterprise, beside each enterprise's share of
// the runs. Every number is also in the table under "Show the numbers", so nothing is readable
// only by pointing at a bar.

const CHART_HEIGHT_PX = 200;
/** Room above the tallest column for its total. */
const CHART_TOP_ROOM_PX = 20;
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

function weekTotals(weekly: WeeklyRuns): number[] {
  return weekly.weekLabels.map((_, week) =>
    weekly.series.reduce((sum, series) => sum + series.weeks[week], 0),
  );
}

function columnDescription(
  weekly: WeeklyRuns,
  week: number,
  total: number,
): string {
  const parts = weekly.series
    .filter((series) => series.weeks[week] > 0)
    .map((series) => `${series.name} ${formatCount(series.weeks[week])}`);
  return `${weekly.weekLabels[week]}: ${plural(total, "run")}${parts.length ? `, ${parts.join(", ")}` : ""}`;
}

function Chart({ weekly }: { weekly: WeeklyRuns }) {
  const totals = weekTotals(weekly);
  const busiest = Math.max(0, ...totals);
  const step = niceStep(busiest);
  const top = Math.max(step, Math.ceil(busiest / step) * step);
  const grid: number[] = [];
  for (let value = 0; value <= top; value += step) grid.push(value);
  return (
    <div className="flex gap-2">
      <div
        aria-hidden
        className="relative w-10 shrink-0 text-right text-[11px] text-ink-muted tabular-nums"
        style={{ height: CHART_HEIGHT_PX, marginTop: CHART_TOP_ROOM_PX }}
      >
        {grid.map((value) => (
          <span
            key={value}
            className="absolute right-0"
            style={{
              bottom: `${(value / top) * 100}%`,
              transform: "translateY(50%)",
            }}
          >
            {formatCount(value)}
          </span>
        ))}
      </div>
      <div className="min-w-0 flex-1">
        <ul
          aria-label="Runs per week, stacked by enterprise"
          className="relative flex items-end gap-3 border-b border-line"
          style={{ height: CHART_HEIGHT_PX + CHART_TOP_ROOM_PX }}
        >
          {grid.slice(1).map((value) => (
            <li
              key={value}
              aria-hidden
              className="pointer-events-none absolute inset-x-0 border-t border-line/70"
              style={{ bottom: `${(value / top) * CHART_HEIGHT_PX}px` }}
            />
          ))}
          {weekly.weekLabels.map((label, week) => (
            <li
              key={label}
              className="relative flex h-full min-w-0 flex-1 flex-col justify-end"
            >
              <span className="sr-only">
                {columnDescription(weekly, week, totals[week])}
              </span>
              <span
                aria-hidden
                className="mb-0.5 text-center text-[11px] font-semibold text-ink tabular-nums"
              >
                {formatCount(totals[week])}
              </span>
              <div aria-hidden className="flex flex-col-reverse">
                {weekly.series.map((series, index) => {
                  const runs = series.weeks[week];
                  if (runs <= 0) return null;
                  const style: CSSProperties = {
                    height: `${(runs / top) * CHART_HEIGHT_PX}px`,
                    background: colourOf(series, index),
                  };
                  return (
                    <span
                      key={series.id}
                      className="block min-h-px border-t border-t-background first:border-t-0"
                      style={style}
                    />
                  );
                })}
              </div>
            </li>
          ))}
        </ul>
        <ol aria-hidden className="mt-1 flex gap-3 text-[11px] text-ink-muted">
          {weekly.weekLabels.map((label) => (
            <li key={label} className="min-w-0 flex-1 text-center">
              {label.replace("Week ending ", "")}
            </li>
          ))}
        </ol>
      </div>
    </div>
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

function Legend({ weekly }: { weekly: WeeklyRuns }) {
  return (
    <ul
      aria-label="Enterprise colours"
      className="flex flex-wrap gap-x-3 gap-y-1 text-[13px] text-ink-muted"
    >
      {weekly.series.map((series, index) => (
        <li key={series.id} className="inline-flex items-center gap-1.5">
          <ColourDot colour={colourOf(series, index)} />
          {series.name}
        </li>
      ))}
    </ul>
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
      className="min-w-0"
    >
      <PanelHeader
        compact
        title="Runs per week by enterprise"
        titleId="overview-weekly-heading"
        actions={weekly && !empty && <Legend weekly={weekly} />}
      />
      {children ??
        (weekly &&
          (empty ? (
            <NoRuns weekly={weekly} />
          ) : (
            <div className="space-y-3">
              <Chart weekly={weekly} />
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
  return (
    <GlassPanel
      as="section"
      aria-labelledby="overview-share-heading"
      className="min-w-0"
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
                {weekly.series.map((series, index) => (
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
              <p className="mt-3 text-[13px] text-ink-muted">
                Share of the runs recorded in these weeks. It says where runs
                came from, not how they ended.
              </p>
            </>
          )))}
    </GlassPanel>
  );
}
