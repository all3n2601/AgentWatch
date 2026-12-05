import { dayLabel, formatDecimal, MS_PER_DAY } from "./analysis-format";
import type { Projection, StoragePoint } from "./server-load-view";

// Geometry of the stored-payload chart in pixels of the drawn box, so the chart can redraw at
// any width and the drawing is testable without a browser. The measured line steps up at the
// end of each week by what that week stored (weekly totals say nothing finer); the dotted fan
// is the estimate and starts at today's measured total.

const WEEK_MS = 7 * MS_PER_DAY;
const NICE_STEPS = [1, 2, 2.5, 5, 10] as const;
const TARGET_GRID_LINES = 4;

export type ByteUnit = {
  name: "gigabytes" | "megabytes" | "kilobytes";
  size: number;
};

export function byteUnit(maximum: number): ByteUnit {
  if (maximum >= 1e9) return { name: "gigabytes", size: 1e9 };
  if (maximum >= 1e6) return { name: "megabytes", size: 1e6 };
  return { name: "kilobytes", size: 1e3 };
}

/** A round grid step that splits `maximum` into about TARGET_GRID_LINES parts. */
export function niceStep(maximum: number): number {
  if (!(maximum > 0)) return 1;
  const rough = maximum / TARGET_GRID_LINES;
  const power = 10 ** Math.floor(Math.log10(rough));
  return power * (NICE_STEPS.find((step) => step * power >= rough) ?? 10);
}

export type StorageChartGeometry = {
  width: number;
  height: number;
  left: number;
  right: number;
  top: number;
  bottom: number;
  unit: ByteUnit;
  grid: { y: number; label: string }[];
  measuredPath: string;
  measuredArea: string;
  now: { x: number; y: number; label: string };
  fan: {
    area: string;
    low: { x: number; y: number; label: string };
    typical: { x: number; y: number; label: string };
    high: { x: number; y: number; label: string };
    typicalLine: string;
  } | null;
  xLabels: { x: number; label: string; anchor: "start" | "middle" | "end" }[];
  weeks: { x: number; width: number; point: StoragePoint }[];
};

export function storageChartGeometry({
  points,
  earlierBytes,
  projection,
  asOf,
  width,
  height,
}: {
  points: readonly StoragePoint[];
  earlierBytes: number;
  projection: Projection | null;
  asOf: string;
  width: number;
  height: number;
}): StorageChartGeometry | null {
  if (points.length === 0 || width <= 0 || height <= 0) return null;
  const narrow = width < 520;
  const left = 48;
  const right = projection ? (narrow ? 44 : 112) : 16;
  const top = 26;
  const bottom = 30;
  const nowMs = Date.parse(asOf);
  const startMs = Date.parse(`${points[0].weekStart}T00:00:00Z`);
  const endMs = projection ? nowMs + projection.horizonWeeks * WEEK_MS : nowMs;
  const stored = points[points.length - 1].cumulative;
  const highest = Math.max(stored, projection?.high ?? 0);
  const unit = byteUnit(highest);
  const step = niceStep(highest / unit.size) * unit.size;
  const yMax = Math.max(step, Math.ceil(highest / step) * step);
  const x = (ms: number) =>
    left +
    ((ms - startMs) / Math.max(1, endMs - startMs)) * (width - left - right);
  const y = (bytes: number) =>
    height - bottom - (bytes / yMax) * (height - top - bottom);
  const format = (bytes: number) => {
    const value = bytes / unit.size;
    return formatDecimal(value, value < 10 && value % 1 !== 0 ? 1 : 0);
  };
  const grid = [];
  for (let value = 0; value <= yMax + 1; value += step)
    grid.push({ y: y(value), label: format(value) });

  // Step up at each week's end (or today, for the current week) by what it stored.
  let path = `M${x(startMs)},${y(earlierBytes)}`;
  let previous = earlierBytes;
  const weeks = points.map((point) => {
    const weekStartMs = Date.parse(`${point.weekStart}T00:00:00Z`);
    const weekEndMs = Math.min(weekStartMs + WEEK_MS, nowMs);
    path += ` L${x(weekEndMs)},${y(previous)} L${x(weekEndMs)},${y(point.cumulative)}`;
    previous = point.cumulative;
    return {
      x: x(weekStartMs),
      width: Math.max(4, x(weekEndMs) - x(weekStartMs)),
      point,
    };
  });
  const area = `${path} L${x(nowMs)},${y(0)} L${x(startMs)},${y(0)} Z`;
  const inUnit = (bytes: number) => formatDecimal(bytes / unit.size, 1);

  const fan = projection
    ? {
        area: `M${x(nowMs)},${y(stored)} L${x(endMs)},${y(projection.high)} L${x(endMs)},${y(projection.low)} Z`,
        typicalLine: `M${x(nowMs)},${y(stored)} L${x(endMs)},${y(projection.typical)}`,
        high: {
          x: x(endMs),
          y: y(projection.high),
          label: `${narrow ? "" : "high "}${inUnit(projection.high)}`,
        },
        typical: {
          x: x(endMs),
          y: y(projection.typical),
          label: `${narrow ? "" : "typical "}${inUnit(projection.typical)}`,
        },
        low: {
          x: x(endMs),
          y: y(projection.low),
          label: `${narrow ? "" : "low "}${inUnit(projection.low)}`,
        },
      }
    : null;

  const xLabels: StorageChartGeometry["xLabels"] = [
    { x: x(startMs), label: dayLabel(points[0].weekStart), anchor: "start" },
  ];
  if (projection) {
    if (!narrow)
      xLabels.push({ x: x(nowMs), label: "today", anchor: "middle" });
    xLabels.push({
      x: x(endMs),
      label: narrow
        ? `+${projection.horizonWeeks} weeks`
        : `${projection.horizonWeeks} weeks ahead`,
      anchor: "end",
    });
  } else xLabels.push({ x: x(nowMs), label: "today", anchor: "end" });

  return {
    width,
    height,
    left,
    right,
    top,
    bottom,
    unit,
    grid,
    measuredPath: path,
    measuredArea: area,
    now: { x: x(nowMs), y: y(stored), label: `${inUnit(stored)} stored now` },
    fan,
    xLabels,
    weeks,
  };
}
