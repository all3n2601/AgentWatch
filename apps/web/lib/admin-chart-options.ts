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

/**
 * Where the ring sits. Its centre and radii are relative to its own box (left, top, width,
 * height), and the total is drawn by a second pie series with the same box, so the total is at
 * the ring's centre whatever size the chart is. Every placement names all six keys, so switching
 * placements (the stacked chart's media query) replaces each one rather than merging two.
 */
type RingPlacement = {
  left: number | string;
  top: number | string;
  width: string;
  height: string;
  center: [string, string];
  /** Inner and outer radius, as percentages of half the box's shorter side. */
  radius: [string, string];
};

/** Where the legend sits; `null` clears the opposite edge when a media query switches it. */
type LegendPlacement = {
  top: string | null;
  bottom: number | null;
  left: string;
};

/** Ring in the left half and the legend to its right; the ring shrinks if the box is narrow. */
const SIDE_RING: RingPlacement = {
  left: 0,
  top: 0,
  width: "52%",
  height: "100%",
  center: ["50%", "50%"],
  radius: ["58%", "82%"],
};
const SIDE_LEGEND: LegendPlacement = {
  top: "middle",
  bottom: null,
  left: "56%",
};

/** Ring in the top 72% and the legend under it, for a narrow, tall box. */
const STACKED_RING: RingPlacement = {
  left: 0,
  top: 0,
  width: "100%",
  height: "72%",
  center: ["50%", "50%"],
  radius: ["46%", "64%"],
};
const STACKED_LEGEND: LegendPlacement = {
  top: null,
  bottom: 8,
  left: "center",
};

/**
 * Below this chart height the stacked legend would run across the ring (a fill cell is short
 * when the page is not in its one-screen layout), so the stacked chart goes side by side.
 */
const STACKED_MIN_HEIGHT_PX = 280;

/**
 * Side by side for a short stacked chart. Its cell can be as narrow as the Health sidebar
 * (about 270 px), so the ring takes a little less width to leave its longer legend room.
 */
const SHORT_STACKED_RING: RingPlacement = { ...SIDE_RING, width: "48%" };
const SHORT_STACKED_LEGEND: LegendPlacement = { ...SIDE_LEGEND, left: "50%" };

/**
 * An empty ring is drawn shorter (72 px on Home), and its hole is too small for the number and
 * the caption together, so it shows the zero alone, at this size.
 */
const EMPTY_TOTAL_FONT_SIZE_PX = 18;

/**
 * The total's font size. The ring's hole is sized by the chart, not the text, so a longer total
 * is set smaller to stay inside the hole of the shortest ring that shows one (112 px tall).
 */
function totalFontSizePx(total: number): number {
  if (total === 0) return EMPTY_TOTAL_FONT_SIZE_PX;
  const digits = String(total).length;
  if (digits <= 2) return 26;
  if (digits === 3) return 22;
  return 18;
}

/** The ring's series and the total in its hole, both in `place`. */
function ringSeries(place: RingPlacement) {
  const { radius, ...box } = place;
  return [
    { ...box, radius },
    { ...box, radius: ["0%", radius[0]] },
  ];
}

function donut(
  slices: readonly DonutSlice[],
  t: ChartTheme,
  place: RingPlacement,
  legendPlace: LegendPlacement,
) {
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
  const [ring, hole] = ringSeries(place);
  const totalSizePx = totalFontSizePx(total);
  return {
    ...b,
    tooltip: { ...b.tooltip, trigger: "item" },
    legend: {
      ...pillLegend(t),
      orient: "vertical",
      ...legendPlace,
      itemGap: 12,
      // Only the slices: the total's series has no legend entry.
      data: slices.map((slice) => slice.label),
      formatter: (name: string) => `${name}   ${counts.get(name) ?? 0}`,
    },
    series: [
      {
        type: "pie",
        ...ring,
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
      {
        // An invisible disc filling the hole, whose centred label is the total and its caption.
        // A pie label at "center" is placed at the series' own centre, so it cannot drift from
        // the ring the way a separately positioned title did.
        type: "pie",
        ...hole,
        silent: true,
        animation: false,
        tooltip: { show: false },
        emphasis: { disabled: true },
        itemStyle: { color: "transparent" },
        labelLine: { show: false },
        label: {
          show: true,
          position: "center",
          formatter:
            total === 0 ? "{total|0}" : `{total|${total}}\n{caption|in total}`,
          rich: {
            total: {
              color: t.ink,
              fontSize: totalSizePx,
              fontWeight: 700,
              fontFamily: t.fontFamily,
              lineHeight: totalSizePx + 2,
            },
            caption: {
              color: t.inkMuted,
              fontSize: 12,
              fontFamily: t.fontFamily,
              lineHeight: 14,
            },
          },
        },
        data: [{ name: "Total", value: 1 }],
      },
    ],
  };
}

/** A ring of parts of a whole with rounded ends, the total in its middle and counts in the legend. */
export function donutOption(
  slices: readonly DonutSlice[],
  t: ChartTheme,
): EChartsCoreOption {
  return donut(slices, t, SIDE_RING, SIDE_LEGEND);
}

/**
 * The same ring with its legend underneath, for a narrow, tall box. In a box too short for that,
 * ECharts' media query puts the legend beside the ring instead, as `donutOption` does.
 */
export function stackedDonutOption(
  slices: readonly DonutSlice[],
  t: ChartTheme,
): EChartsCoreOption {
  return {
    ...donut(slices, t, STACKED_RING, STACKED_LEGEND),
    media: [
      // No query: the placement whenever no other entry matches, so a box that grows back
      // past the threshold returns to the stacked layout.
      {
        option: {
          legend: STACKED_LEGEND,
          series: ringSeries(STACKED_RING),
        },
      },
      {
        query: { maxHeight: STACKED_MIN_HEIGHT_PX - 1 },
        option: {
          legend: SHORT_STACKED_LEGEND,
          series: ringSeries(SHORT_STACKED_RING),
        },
      },
    ],
  };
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
