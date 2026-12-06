import type { EChartsCoreOption } from "echarts/core";
import type { ActivityGrid, RunOutcomes } from "./admin-overview-view";
import type { WeeklyRuns } from "./admin-overview-view";
import type { ChartTheme } from "./chart-theme";

// The ECharts options for the platform-admin pages, one pure function per chart: data and theme
// in, option out, so what a chart plots is tested without a browser. A chart never plots a value
// the page does not also give as text.

const OTHER_ID = "other";

const HTML_ESCAPES: Record<string, string> = {
  "&": "&amp;",
  "<": "&lt;",
  ">": "&gt;",
  '"': "&quot;",
  "'": "&#39;",
};

/**
 * A tooltip formatter that returns a string is parsed as HTML, and enterprise names are typed by
 * people, so every interpolated string is escaped before it goes into one.
 */
export const escapeHtml = (text: string) =>
  text.replace(/[&<>"']/g, (char) => HTML_ESCAPES[char]);

/** Axis, grid and tooltip settings shared by every chart. */
function base(t: ChartTheme) {
  const axis = {
    axisLine: { lineStyle: { color: t.line } },
    axisTick: { show: false },
    axisLabel: { color: t.inkMuted, fontSize: 11 },
  };
  return {
    animation: !t.reducedMotion,
    textStyle: { color: t.inkMuted, fontFamily: t.fontFamily },
    axis,
    valueAxis: {
      type: "value" as const,
      minInterval: 1,
      axisLabel: { color: t.inkMuted, fontSize: 11 },
      splitLine: { lineStyle: { color: t.line, opacity: 0.7 } },
    },
    tooltip: {
      confine: true,
      backgroundColor: t.surface,
      borderColor: t.line,
      textStyle: { color: t.ink, fontSize: 12 },
    },
    legend: {
      top: 0,
      left: 0,
      itemGap: 16,
      icon: "circle",
      itemWidth: 8,
      itemHeight: 8,
      textStyle: { color: t.inkMuted, fontSize: 12 },
    },
  };
}

/** Week labels without the repeated "Week ending " prefix. */
const shortWeeks = (labels: readonly string[]) =>
  labels.map((label) => label.replace("Week ending ", ""));

/** Runs per week, one stacked bar segment per enterprise. */
export function weeklyRunsOption(
  weekly: WeeklyRuns,
  t: ChartTheme,
): EChartsCoreOption {
  const b = base(t);
  return {
    animation: b.animation,
    textStyle: b.textStyle,
    grid: { left: 4, right: 8, top: 34, bottom: 4, containLabel: true },
    legend: b.legend,
    tooltip: { ...b.tooltip, trigger: "axis", axisPointer: { type: "shadow" } },
    xAxis: {
      type: "category",
      data: shortWeeks(weekly.weekLabels),
      ...b.axis,
    },
    yAxis: b.valueAxis,
    series: weekly.series.map((series, index) => ({
      name: series.name,
      type: "bar",
      stack: "runs",
      barMaxWidth: 48,
      data: series.weeks,
      itemStyle: {
        color: series.id === OTHER_ID ? t.series[5] : t.series[index % 4],
        borderColor: t.surface,
        borderWidth: 1,
      },
      emphasis: { focus: "series" },
    })),
  };
}

/** Row height of the activity heatmap, and room for its week labels. */
export const HEATMAP_ROW_PX = 30;
export const HEATMAP_CHROME_PX = 44;

/** Runs per enterprise per week as a grid of cells, darker for more runs. */
export function activityHeatmapOption(
  grid: ActivityGrid,
  t: ChartTheme,
): EChartsCoreOption {
  const b = base(t);
  const busiest = Math.max(
    1,
    ...grid.rows.flatMap((row) => row.weeks.map((w) => w.runs)),
  );
  const cells = grid.rows.flatMap((row, y) =>
    row.weeks.map((week, x) => ({
      value: [x, y, week.runs],
      finished: week.finished,
      failed: week.failed,
    })),
  );
  const weeks = shortWeeks(grid.weekLabels);
  return {
    animation: b.animation,
    textStyle: b.textStyle,
    grid: { left: 4, right: 8, top: 4, bottom: 24, containLabel: true },
    tooltip: {
      ...b.tooltip,
      formatter: (params: unknown) => {
        const { data } = params as {
          data: {
            value: [number, number, number];
            finished: number;
            failed: number;
          };
        };
        const [x, y, runs] = data.value;
        const unfinished = runs - data.finished - data.failed;
        return `<b>${escapeHtml(grid.rows[y].name)}</b><br/>Week ending ${escapeHtml(weeks[x])}<br/>${runs} ${runs === 1 ? "run" : "runs"}: ${data.finished} finished, ${data.failed} failed${unfinished > 0 ? `, ${unfinished} not finished` : ""}`;
      },
    },
    xAxis: {
      type: "category",
      data: weeks,
      position: "bottom",
      splitArea: { show: false },
      ...b.axis,
    },
    yAxis: {
      type: "category",
      inverse: true,
      data: grid.rows.map((row) => row.name),
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: {
        color: t.ink,
        fontSize: 12,
        width: 130,
        overflow: "truncate",
      },
    },
    visualMap: {
      show: false,
      min: 0,
      max: busiest,
      inRange: { color: [t.track, t.brand] },
    },
    series: [
      {
        type: "heatmap",
        data: cells,
        itemStyle: { borderColor: t.surface, borderWidth: 3, borderRadius: 4 },
        label: {
          show: true,
          fontSize: 11,
          // Dark cells (the busier half of the scale) take white text; light ones take ink.
          color: (params: unknown) =>
            (params as { data: { value: number[] } }).data.value[2] / busiest >
            0.5
              ? "#ffffff"
              : t.ink,
          formatter: (params: unknown) => {
            const runs = (params as { data: { value: number[] } }).data
              .value[2];
            return runs > 0 ? String(runs) : "";
          },
        },
        emphasis: { itemStyle: { borderColor: t.ink } },
      },
    ],
  };
}

/** Finished, failed and not-finished runs per week across all enterprises, stacked. */
export function outcomesOption(
  outcomes: RunOutcomes,
  t: ChartTheme,
): EChartsCoreOption {
  const b = base(t);
  const stack = (name: string, data: number[], color: string) => ({
    name,
    type: "bar",
    stack: "outcomes",
    barMaxWidth: 40,
    data,
    itemStyle: { color, borderColor: t.surface, borderWidth: 1 },
    emphasis: { focus: "series" },
  });
  return {
    animation: b.animation,
    textStyle: b.textStyle,
    grid: { left: 4, right: 8, top: 34, bottom: 4, containLabel: true },
    legend: b.legend,
    tooltip: { ...b.tooltip, trigger: "axis", axisPointer: { type: "shadow" } },
    xAxis: {
      type: "category",
      data: shortWeeks(outcomes.weekLabels),
      ...b.axis,
    },
    yAxis: b.valueAxis,
    series: [
      stack("Finished", outcomes.finished, t.brand),
      stack("Failed", outcomes.failed, t.danger),
      stack("Not finished", outcomes.notFinished, t.series[5]),
    ],
  };
}
