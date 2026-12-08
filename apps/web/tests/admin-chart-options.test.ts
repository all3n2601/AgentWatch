import assert from "node:assert/strict";
import test from "node:test";
import {
  activityHeatmapOption,
  barsOption,
  donutOption,
  escapeHtml,
  hourlyAreaOption,
  outcomesOption,
  stackedDonutOption,
  weeklyRunsOption,
} from "../lib/admin-chart-options";
import type {
  ActivityGrid,
  RunOutcomes,
  WeeklyRuns,
} from "../lib/admin-overview-view";
import { readChartTheme, withAlpha } from "../lib/chart-theme";

const theme = readChartTheme(() => "", false);
const labels = [
  "Week ending 20 Nov",
  "Week ending 27 Nov",
  "Week ending 4 Dec",
];

// An ECharts option is a deeply nested, open-ended object; these tests read a few fields of it.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Loose = Record<string, any>;

/** The solid colour a fill starts from: the first stop of a gradient, or the colour itself. */
const topColour = (fill: Loose | string): string =>
  typeof fill === "string" ? fill : fill.colorStops[0].color;

test("the theme falls back to fixed colours when no token can be read, and carries reduced motion", () => {
  assert.equal(theme.series.length, 6);
  assert.equal(theme.reducedMotion, false);
  const custom = readChartTheme(
    (token) => (token === "--color-ink" ? " #111111 " : ""),
    true,
  );
  assert.equal(custom.ink, "#111111");
  assert.equal(custom.reducedMotion, true);
});

test("the weekly chart stacks one bar series per enterprise with Other in the neutral colour", () => {
  const weekly: WeeklyRuns = {
    weekLabels: labels,
    weekDays: 7,
    totalRuns: 9,
    series: [
      { id: "a", name: "Acme", weeks: [1, 2, 3], total: 6, share: 0.66 },
      { id: "other", name: "Other", weeks: [1, 1, 1], total: 3, share: 0.33 },
    ],
  };
  const option = weeklyRunsOption(weekly, theme) as Loose;
  assert.deepEqual(option.xAxis.data, ["20 Nov", "27 Nov", "4 Dec"]);
  assert.deepEqual(
    option.series.map((s: Loose) => [s.name, s.stack, s.data]),
    [
      ["Acme", "runs", [1, 2, 3]],
      ["Other", "runs", [1, 1, 1]],
    ],
  );
  assert.equal(topColour(option.series[0].itemStyle.color), theme.series[0]);
  assert.equal(topColour(option.series[1].itemStyle.color), theme.series[5]);
  assert.equal(option.animation, true);
});

test("reduced motion turns the animation off", () => {
  const still = readChartTheme(() => "", true);
  const option = outcomesOption(
    {
      weekLabels: labels,
      finished: [0, 0, 0],
      failed: [0, 0, 0],
      notFinished: [0, 0, 0],
      totalRuns: 0,
    },
    still,
  ) as Loose;
  assert.equal(option.animation, false);
});

test("the heatmap plots every cell as week, row and runs and scales to the busiest cell", () => {
  const grid: ActivityGrid = {
    weekLabels: labels,
    hiddenCount: 0,
    totalRuns: 14,
    rows: [
      {
        id: "a",
        name: "Acme",
        total: 12,
        weeks: [
          { runs: 0, finished: 0, failed: 0 },
          { runs: 4, finished: 3, failed: 1 },
          { runs: 8, finished: 8, failed: 0 },
        ],
      },
      {
        id: "b",
        name: "Birch",
        total: 2,
        weeks: [
          { runs: 2, finished: 1, failed: 0 },
          { runs: 0, finished: 0, failed: 0 },
          { runs: 0, finished: 0, failed: 0 },
        ],
      },
    ],
  };
  const option = activityHeatmapOption(grid, theme) as Loose;
  const data = option.series[0].data as Loose[];
  assert.equal(data.length, 6);
  assert.deepEqual(data[2].value, [2, 0, 8]);
  assert.deepEqual(data[3].value, [0, 1, 2]);
  assert.equal(option.visualMap.max, 8);
  assert.deepEqual(option.yAxis.data, ["Acme", "Birch"]);
  const tooltip = option.tooltip.formatter({ data: data[1] }) as string;
  assert.match(tooltip, /Acme/);
  assert.match(tooltip, /4 runs: 3 finished, 1 failed/);
  assert.match(tooltip, /27 Nov/);
  // Empty cells show no label; cells with runs show the number.
  assert.equal(option.series[0].label.formatter({ data: data[0] }), "");
  assert.equal(option.series[0].label.formatter({ data: data[2] }), "8");
});

test("an all-zero heatmap still has a scale of at least one", () => {
  const grid: ActivityGrid = {
    weekLabels: labels,
    hiddenCount: 0,
    totalRuns: 0,
    rows: [
      {
        id: "a",
        name: "Acme",
        total: 0,
        weeks: labels.map(() => ({ runs: 0, finished: 0, failed: 0 })),
      },
    ],
  };
  assert.equal((activityHeatmapOption(grid, theme) as Loose).visualMap.max, 1);
});

test("the outcomes chart stacks finished, failed and not finished in that order", () => {
  const outcomes: RunOutcomes = {
    weekLabels: labels,
    finished: [5, 6, 7],
    failed: [1, 0, 2],
    notFinished: [0, 1, 0],
    totalRuns: 22,
  };
  const option = outcomesOption(outcomes, theme) as Loose;
  assert.deepEqual(
    option.series.map((s: Loose) => [s.name, s.data]),
    [
      ["Finished", [5, 6, 7]],
      ["Failed", [1, 0, 2]],
      ["Not finished", [0, 1, 0]],
    ],
  );
  assert.equal(topColour(option.series[1].itemStyle.color), theme.danger);
});

test("the heatmap tooltip escapes an enterprise name and a week label, so markup in a name is shown as text", () => {
  const hostile = `<img src=x onerror="alert(1)">&'`;
  const grid: ActivityGrid = {
    weekLabels: ["Week ending <b>4 Dec</b>"],
    hiddenCount: 0,
    totalRuns: 1,
    rows: [
      {
        id: "a",
        name: hostile,
        total: 1,
        weeks: [{ runs: 1, finished: 1, failed: 0 }],
      },
    ],
  };
  const option = activityHeatmapOption(grid, theme) as Loose;
  const html = option.tooltip.formatter({
    data: option.series[0].data[0],
  }) as string;
  assert.doesNotMatch(html, /<img/);
  assert.doesNotMatch(html, /<b>4 Dec/);
  assert.match(
    html,
    /&lt;img src=x onerror=&quot;alert\(1\)&quot;&gt;&amp;&#39;/,
  );
  assert.equal(escapeHtml("a<b>&\"'"), "a&lt;b&gt;&amp;&quot;&#39;");
});

test("bars print each value, point horizontal bars down the side and draw the last bar neutral on request", () => {
  const items = [
    { label: "Today", value: 3 },
    { label: "Never used", value: 1 },
  ];
  const vertical = barsOption({ items, neutralLast: true }, theme) as Loose;
  assert.deepEqual(vertical.xAxis.data, ["Today", "Never used"]);
  assert.equal(vertical.series[0].label.show, true);
  assert.equal(
    topColour(vertical.series[0].data[0].itemStyle.color),
    theme.brand,
  );
  assert.equal(
    topColour(vertical.series[0].data[1].itemStyle.color),
    theme.series[5],
  );
  const horizontal = barsOption({ items, horizontal: true }, theme) as Loose;
  assert.deepEqual(horizontal.yAxis.data, ["Today", "Never used"]);
  assert.equal(horizontal.yAxis.inverse, true);
  assert.equal(
    topColour(horizontal.series[0].data[1].itemStyle.color),
    theme.brand,
  );
});

test("the donut gives each slice its tone colour and writes the count beside its name", () => {
  const option = donutOption(
    [
      { label: "Needs help now", value: 2, tone: "danger" },
      { label: "Healthy", value: 5, tone: "success" },
    ],
    theme,
  ) as Loose;
  assert.deepEqual(
    option.series[0].data.map((d: Loose) => [
      d.name,
      d.value,
      topColour(d.itemStyle.color),
    ]),
    [
      ["Needs help now", 2, theme.danger],
      ["Healthy", 5, theme.success],
    ],
  );
  assert.equal(option.legend.formatter("Healthy"), "Healthy   5");
  assert.equal(option.legend.formatter("Unknown"), "Unknown   0");
});

test("the hourly line plots every hour, including hours with nothing, over a time axis", () => {
  const volume = {
    points: [
      [Date.parse("2026-12-06T10:00:00Z"), 0],
      [Date.parse("2026-12-06T11:00:00Z"), 40],
    ] as [number, number][],
    total: 40,
    peak: { at: Date.parse("2026-12-06T11:00:00Z"), records: 40 },
    hours: 2,
  };
  const option = hourlyAreaOption(volume, theme) as Loose;
  assert.equal(option.xAxis.type, "time");
  assert.deepEqual(option.series[0].data, volume.points);
  assert.equal(option.tooltip.valueFormatter(1234), "1,234 records");
});

test("withAlpha blends hex and rgb colours and leaves other forms alone", () => {
  assert.equal(withAlpha("#15803d", 0.5), "rgba(21, 128, 61, 0.5)");
  assert.equal(withAlpha("rgb(1, 2, 3)", 0.5), "rgba(1, 2, 3, 0.5)");
  assert.equal(withAlpha("rgba(1, 2, 3, 0.5)", 0.5), "rgba(1, 2, 3, 0.25)");
  assert.equal(withAlpha("oklch(0.5 0.1 140)", 0.5), "oklch(0.5 0.1 140)");
});

test("the theme passes every token through the colour normaliser", () => {
  const seen: string[] = [];
  const normalised = readChartTheme(
    (token) => (token === "--color-ink" ? "oklch(0.2 0 0)" : ""),
    false,
    "Inter",
    (colour) => {
      seen.push(colour);
      return colour === "oklch(0.2 0 0)" ? "#111111" : colour;
    },
  );
  assert.equal(normalised.ink, "#111111");
  assert.equal(normalised.fontFamily, "Inter");
  assert.ok(seen.length >= 11);
});

test("the stacked donut keeps the same slices and counts but puts the ring above the legend", () => {
  const slices = [
    { label: "Needs help now", value: 2, tone: "danger" as const },
    { label: "Healthy", value: 5, tone: "success" as const },
  ];
  const side = donutOption(slices, theme) as Loose;
  const stacked = stackedDonutOption(slices, theme) as Loose;
  assert.deepEqual(
    stacked.series[0].data.map((d: Loose) => [d.name, d.value]),
    side.series[0].data.map((d: Loose) => [d.name, d.value]),
  );
  assert.equal(stacked.legend.formatter("Healthy"), "Healthy   5");
  assert.equal(stacked.legend.left, "center");
  assert.equal(stacked.legend.bottom, 8);
  assert.equal(side.legend.top, "middle");
  // Stacked, the ring's box is the top of the chart, leaving the bottom to the legend.
  assert.equal(stacked.series[0].width, "100%");
  assert.notEqual(stacked.series[0].height, "100%");
});

/** The keys that place a pie: its box, centre within the box. */
const placement = (series: Loose) => ({
  left: series.left,
  top: series.top,
  width: series.width,
  height: series.height,
  center: series.center,
});

/** Asserts that `hole`, the total's series, fills the hole of `ring` exactly. */
function assertTotalInHole(ring: Loose, hole: Loose) {
  assert.deepEqual(placement(hole), placement(ring));
  assert.equal(hole.radius[1], ring.radius[0]);
}

test("the donut's total and caption are centred in the ring's hole, not placed separately", () => {
  const slices = [
    { label: "Completed", value: 8, tone: "success" as const },
    { label: "Failed", value: 2, tone: "danger" as const },
  ];
  for (const option of [
    donutOption(slices, theme),
    stackedDonutOption(slices, theme),
  ] as Loose[]) {
    // A title is laid out against the whole chart and drifted off the ring; it must not return.
    assert.equal(option.title, undefined);
    const [ring, hole] = option.series;
    assertTotalInHole(ring, hole);
    assert.equal(hole.label.position, "center");
    assert.equal(hole.label.formatter, "{total|10}\n{caption|in total}");
    // The total is a picture of the text beside the chart: no tooltip, hover or legend entry.
    assert.equal(hole.silent, true);
    assert.deepEqual(option.legend.data, ["Completed", "Failed"]);
  }
});

test("a short stacked donut goes side by side, and its total follows the ring there too", () => {
  const option = stackedDonutOption(
    [{ label: "Healthy", value: 3, tone: "success" }],
    theme,
  ) as Loose;
  const [fallback, short] = option.media;
  // The entry without a query restores the stacked layout when the box grows tall again.
  assert.equal(fallback.query, undefined);
  assert.deepEqual(fallback.option.legend, {
    top: option.legend.top,
    bottom: option.legend.bottom,
    left: option.legend.left,
  });
  assert.deepEqual(
    placement(fallback.option.series[0]),
    placement(option.series[0]),
  );
  assertTotalInHole(fallback.option.series[0], fallback.option.series[1]);

  assert.ok(short.query.maxHeight > 0);
  assert.equal(short.option.legend.top, "middle");
  // `null` removes the stacked legend's bottom edge, or both edges would place it.
  assert.equal(short.option.legend.bottom, null);
  assertTotalInHole(short.option.series[0], short.option.series[1]);
});

test("an empty ring shows the zero alone, smaller, so it fits the short empty-state ring", () => {
  const empty = donutOption(
    [
      { label: "Completed", value: 0, tone: "success" },
      { label: "Failed", value: 0, tone: "danger" },
    ],
    theme,
  ) as Loose;
  const one = donutOption(
    [{ label: "Completed", value: 1, tone: "success" }],
    theme,
  ) as Loose;
  const emptyLabel = empty.series[1].label;
  // No caption line: in the 72 px empty-state ring the caption's ends would fall on the ring.
  assert.equal(emptyLabel.formatter, "{total|0}");
  assert.ok(
    emptyLabel.rich.total.fontSize < one.series[1].label.rich.total.fontSize,
  );
});

test("a longer total is set no larger than a shorter one, so four digits stay inside the hole", () => {
  const sizeFor = (value: number) =>
    (
      donutOption(
        [{ label: "Completed", value, tone: "success" }],
        theme,
      ) as Loose
    ).series[1].label.rich.total.fontSize as number;
  const sizes = [7, 42, 420, 4200].map(sizeFor);
  for (let i = 1; i < sizes.length; i += 1) {
    assert.ok(sizes[i] <= sizes[i - 1], `sizes ${sizes.join(", ")}`);
  }
  assert.ok(sizes[3] < sizes[0]);
});
