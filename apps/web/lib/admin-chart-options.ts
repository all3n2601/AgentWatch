import type { EChartsCoreOption } from "echarts/core";
import type { HourlyVolume, LabelledValue } from "./admin-chart-data";
import type {
  ActivityGrid,
  RunOutcomes,
  WeeklyRuns,
} from "./admin-overview-view";
import {
  entrance,
  fade,
  fadeAcross,
  glow,
  pillLegend,
  quietCategoryAxis,
  quietValueAxis,
  tooltipStyle,
} from "./chart-style";
import { withAlpha, type ChartTheme } from "./chart-theme";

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

/** The settings every chart starts from. */
function base(t: ChartTheme) {
  return {
    ...entrance(t),
    textStyle: { color: t.inkMuted, fontFamily: t.fontFamily },
    tooltip: tooltipStyle(t),
  };
}

/** Week labels without the repeated "Week ending " prefix. */
const shortWeeks = (labels: readonly string[]) =>
  labels.map((label) => label.replace("Week ending ", ""));

/** A bar segment: faded fill, glow on hover, rounded at the top only when it ends the stack. */
function segment(
  name: string,
  data: readonly number[],
  colour: string,
  stack: string,
  isTop: boolean,
) {
  return {
    name,
    type: "bar",
    stack,
    barMaxWidth: 46,
    data,
    itemStyle: {
      color: fade(colour, 0.72),
      borderRadius: isTop ? [7, 7, 0, 0] : 0,
      borderColor: withAlpha(colour, 0),
    },
    emphasis: { focus: "series", itemStyle: glow(colour) },
  };
}

/** Index of the last series that has any value in `week`, so that segment takes the rounded cap. */
function capIndexes(columns: readonly (readonly number[])[]): Set<number> {
  const weekCount = Math.max(0, ...columns.map((series) => series.length));
  const caps = new Set<number>();
  for (let week = 0; week < weekCount; week += 1)
    for (let index = columns.length - 1; index >= 0; index -= 1)
      if ((columns[index][week] ?? 0) > 0) {
        caps.add(index);
        break;
      }
  return caps;
}

/** Runs per week, one stacked bar segment per enterprise. */
export function weeklyRunsOption(
  weekly: WeeklyRuns,
  t: ChartTheme,
): EChartsCoreOption {
  const b = base(t);
  const caps = capIndexes(weekly.series.map((series) => series.weeks));
  return {
    ...b,
    grid: { left: 4, right: 8, top: 36, bottom: 4, containLabel: true },
    legend: pillLegend(t),
    tooltip: {
      ...b.tooltip,
      trigger: "axis",
      axisPointer: {
        type: "shadow",
        shadowStyle: { color: withAlpha(t.line, 0.25) },
      },
    },
    xAxis: quietCategoryAxis(t, shortWeeks(weekly.weekLabels)),
    yAxis: quietValueAxis(t),
    series: weekly.series.map((series, index) =>
      segment(
        series.name,
        series.weeks,
        series.id === OTHER_ID ? t.series[5] : t.series[index % 4],
        "runs",
        caps.has(index),
      ),
    ),
  };
}

export type StackedBarsInput = {
  labels: readonly string[];
  series: readonly {
    name: string;
    data: readonly number[];
    tone: "success" | "danger" | "warning" | "info" | "neutral";
  }[];
  /** Leave out the legend and the headroom for it, for a chart whose card draws its own key. */
  compact?: boolean;
};

/** Stacked bars over labelled categories, one coloured segment per series, newest on the right. */
export function stackedBarsOption(
  input: StackedBarsInput,
  t: ChartTheme,
): EChartsCoreOption {
  const b = base(t);
  const colour = {
    success: t.brand,
    danger: t.danger,
    warning: t.warning,
    info: t.info,
    neutral: t.series[5],
  } as const;
  const caps = capIndexes(input.series.map((series) => series.data));
  return {
    ...b,
    grid: {
      left: 4,
      right: 8,
      top: input.compact ? 6 : 30,
      bottom: 4,
      containLabel: true,
    },
    legend: input.compact ? { show: false } : pillLegend(t),
    tooltip: {
      ...b.tooltip,
      trigger: "axis",
      axisPointer: {
        type: "shadow",
        shadowStyle: { color: withAlpha(t.line, 0.25) },
      },
    },
    xAxis: quietCategoryAxis(t, input.labels),
    yAxis: { ...quietValueAxis(t), splitNumber: input.compact ? 2 : 5 },
    series: input.series.map((series, index) =>
      segment(
        series.name,
        series.data,
        colour[series.tone],
        "stack",
        caps.has(index),
      ),
    ),
  };
}

export type StepTimeInput = {
  labels: readonly string[];
  queue: readonly number[];
  execution: readonly number[];
};

/** Seconds each step waited and ran, one stacked horizontal bar per step, first step on top. */
export function stepTimeOption(
  input: StepTimeInput,
  t: ChartTheme,
): EChartsCoreOption {
  const b = base(t);
  const bar = (name: string, data: readonly number[], colour: string) => ({
    name,
    type: "bar",
    stack: "step",
    barMaxWidth: 18,
    data,
    itemStyle: { color: fadeAcross(colour, 0.7), borderRadius: 0 },
    emphasis: { focus: "series", itemStyle: glow(colour) },
  });
  return {
    ...b,
    grid: { left: 4, right: 14, top: 30, bottom: 4, containLabel: true },
    legend: pillLegend(t),
    tooltip: {
      ...b.tooltip,
      trigger: "axis",
      axisPointer: {
        type: "shadow",
        shadowStyle: { color: withAlpha(t.line, 0.2) },
      },
      valueFormatter: (value: unknown) => `${Number(value).toFixed(2)} s`,
    },
    xAxis: {
      ...quietValueAxis(t),
      minInterval: undefined,
      axisLabel: {
        color: t.inkMuted,
        fontSize: 11,
        formatter: (value: number) => `${value} s`,
      },
    },
    yAxis: {
      ...quietCategoryAxis(t, input.labels),
      inverse: true,
      axisLine: { show: false },
      axisLabel: {
        color: t.ink,
        fontSize: 11,
        width: 110,
        overflow: "truncate",
        interval: 0,
      },
    },
    series: [
      bar("Waiting in queue", input.queue, t.info),
      bar("Executing", input.execution, t.brand),
    ],
  };
}

/** Row height of the activity heatmap, and room for its week labels. */
export const HEATMAP_ROW_PX = 30;
export const HEATMAP_CHROME_PX = 44;

/** Runs per enterprise per week as a grid of rounded cells, deeper green for more runs. */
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
    ...b,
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
      ...quietCategoryAxis(t, weeks),
      position: "bottom",
      axisLine: { show: false },
      splitArea: { show: false },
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
      inRange: {
        color: [withAlpha(t.line, 0.35), withAlpha(t.brand, 0.55), t.brand],
      },
    },
    series: [
      {
        type: "heatmap",
        data: cells,
        itemStyle: {
          borderColor: "transparent",
          borderWidth: 3,
          borderRadius: 7,
        },
        label: {
          show: true,
          fontSize: 11,
          fontWeight: 600,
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
        emphasis: {
          itemStyle: { ...glow(t.brand), borderColor: withAlpha(t.ink, 0.5) },
        },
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
  const columns = [outcomes.finished, outcomes.failed, outcomes.notFinished];
  const caps = capIndexes(columns);
  return {
    ...b,
    grid: { left: 4, right: 8, top: 36, bottom: 4, containLabel: true },
    legend: pillLegend(t),
    tooltip: {
      ...b.tooltip,
      trigger: "axis",
      axisPointer: {
        type: "shadow",
        shadowStyle: { color: withAlpha(t.line, 0.25) },
      },
    },
    xAxis: quietCategoryAxis(t, shortWeeks(outcomes.weekLabels)),
    yAxis: quietValueAxis(t),
    series: [
      segment("Finished", outcomes.finished, t.brand, "outcomes", caps.has(0)),
      segment("Failed", outcomes.failed, t.danger, "outcomes", caps.has(1)),
      segment(
        "Not finished",
        outcomes.notFinished,
        t.series[5],
        "outcomes",
        caps.has(2),
      ),
    ],
  };
}

/** Bars for a few labelled values, with each value printed on its bar. */
export type BarsInput = {
  items: readonly LabelledValue[];
  /** Horizontal bars with the labels down the side, for long labels or many bars. */
  horizontal?: boolean;
  /** Draw the last bar in the neutral colour ("Never used", "No run yet"). */
  neutralLast?: boolean;
  /**
   * For a short card in a row of cards: smaller type, less headroom, labels that wrap or thin
   * out, and no "0" printed on an empty bar (the faint track still shows it is empty).
   */
  compact?: boolean;
};

export function barsOption(input: BarsInput, t: ChartTheme): EChartsCoreOption {
  const b = base(t);
  const {
    items,
    horizontal = false,
    neutralLast = false,
    compact = false,
  } = input;
  const fewLabels = items.length <= 6;
  const category = {
    ...quietCategoryAxis(
      t,
      items.map((item) => item.label),
    ),
    inverse: horizontal,
    axisLine: horizontal ? { show: false } : quietCategoryAxis(t, []).axisLine,
    axisLabel: {
      color: horizontal ? t.ink : t.inkMuted,
      fontSize: compact ? 10 : 11,
      margin: compact ? 6 : 10,
      width: horizontal
        ? compact
          ? 96
          : 120
        : compact && fewLabels
          ? 72
          : undefined,
      overflow:
        compact && !horizontal && fewLabels
          ? ("break" as const)
          : ("truncate" as const),
      // Many labels in a narrow card: let the chart drop the ones that would overlap.
      interval: compact && !horizontal && !fewLabels ? ("auto" as const) : 0,
    },
  };
  const value = {
    ...quietValueAxis(t),
    show: false,
    splitLine: { show: false },
  };
  return {
    ...b,
    grid: {
      left: 4,
      right: horizontal ? 30 : 8,
      top: compact ? 14 : 20,
      bottom: 4,
      containLabel: true,
    },
    tooltip: {
      ...b.tooltip,
      trigger: "axis",
      axisPointer: {
        type: "shadow",
        shadowStyle: { color: withAlpha(t.line, 0.2) },
      },
    },
    xAxis: horizontal ? value : category,
    yAxis: horizontal ? category : value,
    series: [
      {
        type: "bar",
        barMaxWidth: horizontal ? (compact ? 11 : 16) : compact ? 26 : 34,
        showBackground: true,
        backgroundStyle: {
          color: withAlpha(t.line, 0.28),
          borderRadius: horizontal ? [0, 8, 8, 0] : [8, 8, 0, 0],
        },
        data: items.map((item, index) => {
          const colour =
            neutralLast && index === items.length - 1 ? t.series[5] : t.brand;
          return {
            value: item.value,
            itemStyle: {
              color: horizontal ? fadeAcross(colour, 0.6) : fade(colour, 0.6),
              borderRadius: horizontal ? [0, 8, 8, 0] : [8, 8, 0, 0],
            },
            emphasis: { itemStyle: glow(colour) },
          };
        }),
        label: {
          show: true,
          position: horizontal ? "right" : "top",
          color: t.ink,
          fontSize: compact ? 10 : 11,
          fontWeight: 600,
          formatter: compact
            ? (point: { value: unknown }) =>
                point.value === 0 ? "" : String(point.value)
            : undefined,
        },
      },
    ],
  };
}

export type DonutSlice = {
  label: string;
  value: number;
  tone: "danger" | "warning" | "success" | "neutral" | "info";
};

function donut(
  slices: readonly DonutSlice[],
  t: ChartTheme,
  stacked: boolean,
): EChartsCoreOption {
  const b = base(t);
  const colour = {
    danger: t.danger,
    warning: t.warning,
    success: t.success,
    neutral: t.series[5],
    info: t.info,
  } as const;
  const counts = new Map(slices.map((slice) => [slice.label, slice.value]));
  const total = slices.reduce((sum, slice) => sum + slice.value, 0);
  // Side by side the ring is on the left and the legend beside it; stacked, the legend sits
  // under the ring, for a narrow tall box.
  const ringX = stacked ? "50%" : "26%";
  const ringY = stacked ? "36%" : "50%";
  return {
    ...b,
    tooltip: { ...b.tooltip, trigger: "item" },
    title: {
      text: String(total),
      subtext: "in total",
      left: ringX,
      top: stacked ? "28%" : "center",
      textAlign: "center",
      itemGap: 2,
      textStyle: {
        color: t.ink,
        fontSize: 26,
        fontWeight: 700,
        fontFamily: t.fontFamily,
      },
      subtextStyle: {
        color: t.inkMuted,
        fontSize: 12,
        fontFamily: t.fontFamily,
      },
    },
    legend: {
      ...pillLegend(t),
      orient: "vertical",
      ...(stacked
        ? { top: undefined, bottom: 8, left: "center" }
        : { top: "middle", left: "56%" }),
      itemGap: 12,
      formatter: (name: string) => `${name}   ${counts.get(name) ?? 0}`,
    },
    series: [
      {
        type: "pie",
        radius: stacked ? ["46%", "64%"] : ["58%", "82%"],
        center: [ringX, ringY],
        padAngle: 3,
        avoidLabelOverlap: true,
        label: { show: false },
        itemStyle: {
          borderRadius: 10,
          borderColor: "transparent",
          borderWidth: 2,
        },
        emphasis: { scale: true, scaleSize: 6 },
        animationType: "expansion",
        data: slices.map((slice) => ({
          name: slice.label,
          value: slice.value,
          itemStyle: { color: fade(colour[slice.tone], 0.75) },
          emphasis: { itemStyle: glow(colour[slice.tone]) },
        })),
      },
    ],
  };
}

/** A ring of parts of a whole with rounded ends, the total in its middle and counts in the legend. */
export function donutOption(
  slices: readonly DonutSlice[],
  t: ChartTheme,
): EChartsCoreOption {
  return donut(slices, t, false);
}

/** The same ring with its legend underneath, for a narrow, tall box. */
export function stackedDonutOption(
  slices: readonly DonutSlice[],
  t: ChartTheme,
): EChartsCoreOption {
  return donut(slices, t, true);
}

/** Records stored per hour as a smooth line with a soft fill under it. */
export function hourlyAreaOption(
  volume: HourlyVolume,
  t: ChartTheme,
): EChartsCoreOption {
  const b = base(t);
  return {
    ...b,
    animationDuration: t.reducedMotion ? 0 : 1300,
    grid: { left: 4, right: 12, top: 16, bottom: 4, containLabel: true },
    tooltip: {
      ...b.tooltip,
      trigger: "axis",
      axisPointer: {
        type: "line",
        lineStyle: { color: withAlpha(t.brand, 0.5), type: "dashed" },
      },
      valueFormatter: (value: unknown) =>
        `${Number(value).toLocaleString("en-US")} records`,
    },
    xAxis: {
      type: "time",
      axisLine: { lineStyle: { color: withAlpha(t.line, 0.8) } },
      axisTick: { show: false },
      axisLabel: { color: t.inkMuted, fontSize: 11, hideOverlap: true },
      splitLine: { show: false },
    },
    yAxis: { ...quietValueAxis(t), minInterval: undefined },
    series: [
      {
        name: "Records stored",
        type: "line",
        showSymbol: false,
        smooth: 0.25,
        sampling: "lttb",
        data: volume.points,
        lineStyle: { color: t.brand, width: 2, ...glow(t.brand) },
        itemStyle: { color: t.brand },
        areaStyle: {
          color: {
            type: "linear",
            x: 0,
            y: 0,
            x2: 0,
            y2: 1,
            colorStops: [
              { offset: 0, color: withAlpha(t.brand, 0.32) },
              { offset: 1, color: withAlpha(t.brand, 0) },
            ],
          },
        },
        emphasis: { disabled: true },
        // The busiest hour, named on the line so the story does not need a sentence under it.
        markPoint: volume.peak
          ? {
              symbolSize: 7,
              itemStyle: { color: t.brand },
              label: {
                show: true,
                position: "left",
                color: t.ink,
                fontSize: 11,
                fontWeight: 600,
                formatter: `Busiest hour: ${volume.peak.records.toLocaleString("en-US")}`,
              },
              data: [{ coord: [volume.peak.at, volume.peak.records] }],
              animation: false,
            }
          : undefined,
      },
    ],
  };
}
