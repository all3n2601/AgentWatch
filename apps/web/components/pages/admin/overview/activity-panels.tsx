import { GlassPanel, PanelHeader } from "@/components/ui/glass-panel";
import { EmptyState } from "@/components/widgets/state-views";
import type { ActivityGrid, RunOutcomes } from "@/lib/admin-overview-view";
import { formatCount, formatDecimal, plural } from "@/lib/analysis-format";
import { StackTableRegion } from "../analysis/analysis-parts";
import { ActivityHeatmap, RunOutcomesChart } from "./overview-charts";

// Two cards under the weekly chart: where runs came from week by week (a grid of cells, one row
// per enterprise) and how they ended. Each carries the table of every value under "Show the
// numbers", so no figure is readable only by pointing at a cell or a bar.

function NoRuns({ weeks }: { weeks: number }) {
  return (
    <EmptyState
      title="No runs in these weeks"
      detail={`No enterprise recorded a run in the last ${plural(weeks, "week")}.`}
      className="py-6"
    />
  );
}

/** Failed runs as a share of finished plus failed ones; null when none of either. */
function failedShare(finished: number, failed: number): number | null {
  return finished + failed === 0 ? null : failed / (finished + failed);
}

const percent = (share: number | null) =>
  share === null ? "none finished" : `${formatDecimal(share * 100, 1)}%`;

function Details({ children }: { children: React.ReactNode }) {
  return (
    <details className="group">
      <summary className="cursor-pointer text-sm font-medium text-ink underline underline-offset-2">
        Show the numbers
      </summary>
      <div className="mt-3">{children}</div>
    </details>
  );
}

/** One row per enterprise, one cell per week, coloured by the number of runs. */
export function ActivityHeatmapPanel({
  grid,
  children,
}: {
  grid: ActivityGrid | null;
  /** Stands in for the grid when the analysis could not be read. */
  children?: React.ReactNode;
}) {
  const empty = grid && (grid.rows.length === 0 || grid.totalRuns === 0);
  return (
    <GlassPanel
      as="section"
      aria-labelledby="overview-heatmap-heading"
      className="aw-rise min-w-0"
    >
      <PanelHeader
        compact
        title="Activity by enterprise"
        titleId="overview-heatmap-heading"
      />
      {children ??
        (grid &&
          (empty ? (
            <NoRuns weeks={grid.weekLabels.length} />
          ) : (
            <div className="space-y-3">
              <ActivityHeatmap grid={grid} />
              <p className="text-[13px] text-ink-muted">
                Runs started in each week, busiest enterprise first; a darker
                cell is more runs and an empty cell is none.
                {grid.hiddenCount > 0 &&
                  ` ${plural(grid.hiddenCount, "quieter enterprise")} not drawn.`}
              </p>
              <Details>
                <StackTableRegion label="Activity by enterprise table">
                  <table className="aw-stack-table w-full text-left text-[13px]">
                    <caption className="sr-only">
                      Runs per week for each enterprise shown
                    </caption>
                    <thead>
                      <tr>
                        <th scope="col">Enterprise</th>
                        {grid.weekLabels.map((label) => (
                          <th key={label} scope="col">
                            {label}
                          </th>
                        ))}
                        <th scope="col">Total</th>
                      </tr>
                    </thead>
                    <tbody>
                      {grid.rows.map((row) => (
                        <tr key={row.id}>
                          <th scope="row" data-label="Enterprise">
                            <span className="font-semibold text-ink [overflow-wrap:anywhere]">
                              {row.name}
                            </span>
                          </th>
                          {grid.weekLabels.map((label, week) => (
                            <td
                              key={label}
                              data-label={label}
                              className="tabular-nums"
                            >
                              {formatCount(row.weeks[week].runs)}
                            </td>
                          ))}
                          <td
                            data-label="Total"
                            className="font-semibold tabular-nums"
                          >
                            {formatCount(row.total)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </StackTableRegion>
              </Details>
            </div>
          )))}
    </GlassPanel>
  );
}

/** Finished, failed and not-finished runs per week, summed over the enterprises. */
export function RunOutcomesPanel({
  outcomes,
  children,
}: {
  outcomes: RunOutcomes | null;
  /** Stands in for the chart when the analysis could not be read. */
  children?: React.ReactNode;
}) {
  const empty = outcomes && outcomes.totalRuns === 0;
  const last = outcomes ? outcomes.weekLabels.length - 1 : 0;
  return (
    <GlassPanel
      as="section"
      aria-labelledby="overview-outcomes-heading"
      className="aw-rise min-w-0"
    >
      <PanelHeader
        compact
        title="How runs ended"
        titleId="overview-outcomes-heading"
      />
      {children ??
        (outcomes &&
          (empty ? (
            <NoRuns weeks={outcomes.weekLabels.length} />
          ) : (
            <div className="space-y-3">
              <RunOutcomesChart outcomes={outcomes} />
              <p className="text-[13px] text-ink-muted">
                Latest week:{" "}
                {percent(
                  failedShare(outcomes.finished[last], outcomes.failed[last]),
                )}{" "}
                of the runs that ended failed. It counts every enterprise
                together, so one company&apos;s trouble can be hidden in it;
                Customer health judges each against its own usual.
              </p>
              <Details>
                <StackTableRegion label="Run outcomes per week table">
                  <table className="aw-stack-table w-full text-left text-[13px]">
                    <caption className="sr-only">
                      Finished, failed and not finished runs per week, all
                      enterprises together
                    </caption>
                    <thead>
                      <tr>
                        <th scope="col">Week</th>
                        <th scope="col">Finished</th>
                        <th scope="col">Failed</th>
                        <th scope="col">Not finished</th>
                        <th scope="col">Failed share</th>
                      </tr>
                    </thead>
                    <tbody>
                      {outcomes.weekLabels.map((label, week) => (
                        <tr key={label}>
                          <th scope="row" data-label="Week">
                            {label}
                          </th>
                          <td data-label="Finished" className="tabular-nums">
                            {formatCount(outcomes.finished[week])}
                          </td>
                          <td data-label="Failed" className="tabular-nums">
                            {formatCount(outcomes.failed[week])}
                          </td>
                          <td
                            data-label="Not finished"
                            className="tabular-nums"
                          >
                            {formatCount(outcomes.notFinished[week])}
                          </td>
                          <td
                            data-label="Failed share"
                            className="tabular-nums"
                          >
                            {percent(
                              failedShare(
                                outcomes.finished[week],
                                outcomes.failed[week],
                              ),
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </StackTableRegion>
              </Details>
            </div>
          )))}
    </GlassPanel>
  );
}
