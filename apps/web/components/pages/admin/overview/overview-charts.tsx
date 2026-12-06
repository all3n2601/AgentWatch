"use client";

import { EChart } from "@/components/charts/echart";
import {
  HEATMAP_CHROME_PX,
  HEATMAP_ROW_PX,
  activityHeatmapOption,
  outcomesOption,
  weeklyRunsOption,
} from "@/lib/admin-chart-options";
import type {
  ActivityGrid,
  RunOutcomes,
  WeeklyRuns,
} from "@/lib/admin-overview-view";

// Client wrappers that hand the Overview's data to the chart. The numbers also appear in the
// table under "Show the numbers" on each card.

export function WeeklyRunsEChart({ weekly }: { weekly: WeeklyRuns }) {
  return (
    <EChart
      data={weekly}
      build={weeklyRunsOption}
      label="Runs per week, stacked by enterprise"
      height={240}
    />
  );
}

export function ActivityHeatmap({ grid }: { grid: ActivityGrid }) {
  return (
    <EChart
      data={grid}
      build={activityHeatmapOption}
      label="Runs per week for each enterprise, as a grid of cells"
      height={grid.rows.length * HEATMAP_ROW_PX + HEATMAP_CHROME_PX}
    />
  );
}

export function RunOutcomesChart({ outcomes }: { outcomes: RunOutcomes }) {
  return (
    <EChart
      data={outcomes}
      build={outcomesOption}
      label="Finished, failed and unfinished runs per week"
      height={220}
    />
  );
}
