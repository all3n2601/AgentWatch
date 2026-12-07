"use client";

import * as React from "react";
import { bytesWords, dayLabel, formatCount } from "@/lib/analysis-format";
import type {
  DayColumn,
  HeatRow,
  Projection,
  StoragePoint,
} from "@/lib/server-load-view";
import { niceStep, storageChartGeometry } from "@/lib/storage-chart";
import { cn } from "@/lib/utils";
import { ChartDetails, ColorKey, Readout, Swatch } from "./analysis-parts";
import { useRovingReadout } from "./use-roving-readout";

// The Server load charts that respond to the keyboard and pointer. Each chart is one tab stop;
// the arrow keys move between its marks and a polite line reads the focused or hovered one
// out, and a details table under each chart has every number.

const CHART_HEIGHT_PX = 192;
/** Room above the tallest column for its label. */
const CHART_TOP_ROOM_PX = 24;
const STORAGE_CHART_HEIGHT_PX = 240;

/** Keeps a column label inside the chart: labels near an edge align to that edge. */
function labelAnchor(index: number, count: number): string {
  const position = (index + 0.5) / count;
  if (position < 0.2) return "left-0";
  if (position > 0.8) return "right-0";
  return "left-1/2 -translate-x-1/2";
}

function thousandsWords(value: number): string {
  return value >= 1_000
    ? `${formatCount(Math.round(value / 1_000))} thousand`
    : formatCount(value);
}

export function SeriesKey() {
  return (
    <ColorKey
      label="Colours of report types"
      items={[
        {
          id: "sample",
          label: "resource samples",
          swatch: <Swatch className="bg-series-sample" />,
        },
        {
          id: "step",
          label: "step events",
          swatch: <Swatch className="bg-series-step" />,
        },
      ]}
    />
  );
}

/** Reports per day, resource samples below and step events on top. */
export function DailyChart({ days }: { days: readonly DayColumn[] }) {
  const roving = useRovingReadout(days.length);
  const busiest = Math.max(0, ...days.map((day) => day.total));
  const step = niceStep(busiest);
  const top = Math.max(step, Math.ceil(busiest / step) * step);
  const grid: number[] = [];
  for (let value = 0; value <= top; value += step) grid.push(value);
  const scale = busiest / top;
  const shown = roving.shown === null ? null : days[roving.shown];
  return (
    <div>
      <div className="flex gap-2">
        <div
          aria-hidden
          className="relative w-14 shrink-0 text-right text-[11px] text-ink-muted tabular-nums"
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
          <div
            role="group"
            aria-label="Reports received per day. Use the arrow keys to read each day."
            className="relative flex items-end gap-px border-b border-line"
            style={{ height: CHART_HEIGHT_PX + CHART_TOP_ROOM_PX }}
          >
            {grid.slice(1).map((value) => (
              <span
                key={value}
                aria-hidden
                className="pointer-events-none absolute inset-x-0 border-t border-dashed border-line"
                style={{ bottom: `${(value / top) * CHART_HEIGHT_PX}px` }}
              />
            ))}
            {days.map((day, index) => (
              <div
                key={day.day}
                role="img"
                aria-label={day.description}
                {...roving.itemProps(index)}
                className={cn(
                  "relative flex h-full min-w-0 flex-1 flex-col justify-end rounded-t-sm outline-none focus-visible:ring-2 focus-visible:ring-brand",
                  roving.shown === index && "bg-bar-track",
                )}
              >
                {day.labelled && (
                  <span
                    aria-hidden
                    className={cn(
                      "absolute z-10 text-[11px] font-semibold whitespace-nowrap text-ink",
                      labelAnchor(index, days.length),
                      // A phone has room for the busiest day's label only.
                      day.total !== busiest && "max-sm:hidden",
                    )}
                    style={{
                      bottom: `${day.height * scale * CHART_HEIGHT_PX + 2}px`,
                    }}
                  >
                    {day.label}: {thousandsWords(day.total)}
                  </span>
                )}
                <span
                  aria-hidden
                  className="block bg-series-step"
                  style={{
                    height: `${day.height * scale * day.stepShare * CHART_HEIGHT_PX}px`,
                  }}
                />
                <span
                  aria-hidden
                  className="block bg-series-sample"
                  style={{
                    height: `${day.height * scale * (1 - day.stepShare) * CHART_HEIGHT_PX}px`,
                  }}
                />
              </div>
            ))}
          </div>
          <div
            aria-hidden
            className="relative mt-1 h-4 text-[11px] text-ink-muted"
          >
            {days.map((day, index) =>
              day.weekStart ? (
                <span
                  key={day.day}
                  className="absolute -translate-x-1/2 whitespace-nowrap"
                  style={{ left: `${((index + 0.5) / days.length) * 100}%` }}
                >
                  {day.label}
                </span>
              ) : null,
            )}
          </div>
        </div>
      </div>
      <Readout
        id="daily-readout"
        text={shown?.description ?? null}
        idle="Point at a day or tab to the chart and use the arrow keys to read each day."
      />
      <ChartDetails summary="Reports per day as a table">
        <table className="aw-table aw-dense">
          <caption className="sr-only">Reports received per day</caption>
          <thead>
            <tr>
              <th scope="col">Day (UTC)</th>
              <th scope="col">Resource samples</th>
              <th scope="col">Step events</th>
              <th scope="col">Runs</th>
            </tr>
          </thead>
          <tbody>
            {days
              .filter((day) => day.total > 0)
              .map((day) => (
                <tr key={day.day}>
                  <th scope="row">{day.label}</th>
                  <td>{formatCount(day.resourceSamples)}</td>
                  <td>{formatCount(day.stepEvents)}</td>
                  <td>{formatCount(day.runs)}</td>
                </tr>
              ))}
          </tbody>
        </table>
      </ChartDetails>
    </div>
  );
}

const HOURS = Array.from({ length: 24 }, (_, hour) => hour);

/** Width of the day labels; the hour axis and the all-days bars start after it. */
const DAY_LABEL_CLASS = "w-16 shrink-0";
// The label (w-16) plus the row gap (gap-2), in the same spacing unit, so the admin scale moves
// the axis with the labels instead of leaving it behind.
const AXIS_OFFSET_CLASS = "ml-18";

const compactCount = new Intl.NumberFormat("en-US", {
  notation: "compact",
  maximumFractionDigits: 1,
});

/**
 * A day by hour grid of report counts; rows are days that had reports. Each cell that has reports
 * prints its count, and a strip of bars under the grid adds the days together by hour of day, so
 * a few days still show when in the day reports tend to arrive. The grid is one tab stop and the
 * arrow keys read each hour out.
 */
export function HeatGrid({ rows }: { rows: readonly HeatRow[] }) {
  const cells = rows.flatMap((row) => row.cells);
  const roving = useRovingReadout(cells.length, HOURS.length);
  const shown = roving.shown === null ? null : cells[roving.shown];
  const byHour = HOURS.map((hour) =>
    rows.reduce((sum, row) => sum + (row.cells[hour]?.total ?? 0), 0),
  );
  const busiestHour = Math.max(1, ...byHour);
  return (
    <div className="flex min-h-full flex-col gap-4">
      <div
        role="region"
        aria-label="Reports per hour grid, scrolls sideways when narrow"
        tabIndex={0}
        className="overflow-x-auto rounded-lg focus-visible:ring-[3px] focus-visible:ring-brand/40 focus-visible:outline-none"
      >
        <div className="min-w-[44rem] space-y-1.5">
          <div
            aria-hidden
            className={cn(
              AXIS_OFFSET_CLASS,
              "grid grid-cols-24 gap-1 text-xs text-ink-muted",
            )}
          >
            {HOURS.map((hour) => (
              <span key={hour} className="text-center">
                {hour % 3 === 0 ? String(hour).padStart(2, "0") : ""}
              </span>
            ))}
          </div>
          <div
            role="group"
            aria-label="Reports per hour of each day, UTC. Use the arrow keys to move between hours and days."
            className="space-y-1"
          >
            {rows.map((row, rowIndex) => (
              <div key={row.day} className="flex items-center gap-2">
                <span
                  aria-hidden
                  className={cn(
                    DAY_LABEL_CLASS,
                    "text-xs font-medium text-ink",
                  )}
                >
                  {row.label}
                </span>
                <div className="grid flex-1 grid-cols-24 gap-1">
                  {row.cells.map((cell) => {
                    const index = rowIndex * HOURS.length + cell.hour;
                    return (
                      <div
                        key={cell.hour}
                        role="img"
                        aria-label={cell.description}
                        {...roving.itemProps(index)}
                        className={cn(
                          "grid h-10 place-items-center rounded-lg text-[10px] font-semibold outline-none focus-visible:ring-2 focus-visible:ring-brand",
                          cell.level === 0
                            ? "border border-line bg-bar-track/40"
                            : cell.level > 0.6
                              ? "text-white"
                              : "text-ink",
                          roving.shown === index && "ring-2 ring-ink",
                        )}
                        style={
                          cell.level > 0
                            ? {
                                background: `color-mix(in oklab, var(--color-series-volume) ${Math.round(cell.level * 100)}%, var(--color-series-volume-soft))`,
                              }
                            : undefined
                        }
                      >
                        {cell.total > 0
                          ? compactCount.format(cell.total)
                          : null}
                      </div>
                    );
                  })}
                </div>
              </div>
            ))}
          </div>
          <div className="flex items-end gap-2 border-t border-line pt-3">
            <span
              aria-hidden
              className={cn(DAY_LABEL_CLASS, "pb-5 text-xs text-ink-muted")}
            >
              All days
            </span>
            <div aria-hidden className="grid flex-1 grid-cols-24 gap-1">
              {byHour.map((total, hour) => (
                <div key={hour} className="flex flex-col items-center gap-1">
                  <div className="flex h-20 w-full items-end">
                    <div
                      className="w-full rounded-t-md bg-series-volume"
                      style={{
                        height: `${total > 0 ? Math.max((total / busiestHour) * 100, 4) : 0}%`,
                        opacity: total > 0 ? 1 : 0,
                      }}
                    />
                  </div>
                  <span className="text-[10px] text-ink-muted">
                    {hour % 3 === 0 ? String(hour).padStart(2, "0") : ""}
                  </span>
                </div>
              ))}
            </div>
            <p className="sr-only">
              Reports by hour of day, all days together:{" "}
              {byHour
                .map(
                  (total, hour) =>
                    `${String(hour).padStart(2, "0")}:00 ${formatCount(total)}`,
                )
                .join(", ")}
              .
            </p>
          </div>
        </div>
      </div>
      <div className="mt-auto flex flex-wrap items-center justify-between gap-x-6 gap-y-2">
        <div
          aria-hidden
          className="flex items-center gap-2 text-xs text-ink-muted"
        >
          <span>Fewer</span>
          <span
            className="h-2.5 w-28 rounded-full"
            style={{
              background:
                "linear-gradient(to right, color-mix(in oklab, var(--color-series-volume) 30%, var(--color-series-volume-soft)), var(--color-series-volume))",
            }}
          />
          <span>
            more reports in that hour · empty cell: none · hours are UTC
          </span>
        </div>
        <Readout
          id="heat-readout"
          text={shown?.description ?? null}
          idle="Point at an hour, or tab to the grid and use the arrow keys."
        />
      </div>
    </div>
  );
}

function useWidth<T extends HTMLElement>(): [
  React.RefObject<T | null>,
  number,
] {
  const ref = React.useRef<T>(null);
  const [width, setWidth] = React.useState(0);
  React.useEffect(() => {
    const node = ref.current;
    if (!node) return;
    setWidth(node.clientWidth);
    const observer = new ResizeObserver(([entry]) =>
      setWidth(Math.floor(entry.contentRect.width)),
    );
    observer.observe(node);
    return () => observer.disconnect();
  }, []);
  return [ref, width];
}

/** Stored payload over time, measured as a solid line, then a dotted estimate fan. */
export function StorageChart({
  points,
  earlierBytes,
  projection,
  asOf,
}: {
  points: readonly StoragePoint[];
  earlierBytes: number;
  projection: Projection | null;
  asOf: string;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const geometry = storageChartGeometry({
    points,
    earlierBytes,
    projection,
    asOf,
    width,
    height: STORAGE_CHART_HEIGHT_PX,
  });
  const roving = useRovingReadout(points.length);
  const shownWeek = roving.shown === null ? null : points[roving.shown];
  const describe = (point: StoragePoint) =>
    `Week of ${dayLabel(point.weekStart)}: ${bytesWords(point.added)} of payload stored that week, ${bytesWords(point.cumulative)} in all by its end.`;
  return (
    <div>
      <div ref={ref} style={{ height: STORAGE_CHART_HEIGHT_PX }}>
        {geometry && (
          <svg
            width={geometry.width}
            height={geometry.height}
            role="group"
            aria-label={`Stored report payload in ${geometry.unit.name}, measured by week${projection ? ", then an estimate for the next weeks" : ""}. Use the arrow keys to read each week.`}
            className="overflow-visible text-[11px]"
          >
            {geometry.grid.map((line) => (
              <g key={line.y} aria-hidden>
                <line
                  x1={geometry.left}
                  x2={geometry.width - geometry.right}
                  y1={line.y}
                  y2={line.y}
                  className="stroke-line"
                  strokeDasharray="2 3"
                />
                <text
                  x={geometry.left - 6}
                  y={line.y + 4}
                  textAnchor="end"
                  className="fill-ink-muted"
                >
                  {line.label}
                </text>
              </g>
            ))}
            <text
              aria-hidden
              x={geometry.left}
              y={12}
              className="fill-ink-muted"
            >
              {geometry.unit.name}
            </text>
            <path
              aria-hidden
              d={geometry.measuredArea}
              className="fill-series-volume-soft"
            />
            <path
              aria-hidden
              d={geometry.measuredPath}
              className="fill-none stroke-series-volume"
              strokeWidth={2}
            />
            {geometry.fan && (
              <g aria-hidden>
                <path
                  d={geometry.fan.area}
                  className="fill-series-volume-soft stroke-series-volume"
                  strokeDasharray="3 4"
                  strokeWidth={1}
                  opacity={0.8}
                />
                <path
                  d={geometry.fan.typicalLine}
                  className="fill-none stroke-series-volume"
                  strokeDasharray="3 4"
                  strokeWidth={2}
                />
                {[
                  geometry.fan.high,
                  geometry.fan.typical,
                  geometry.fan.low,
                ].map((mark) => (
                  <text
                    key={mark.label}
                    x={mark.x + 6}
                    y={mark.y + 4}
                    className="fill-ink"
                  >
                    {mark.label}
                  </text>
                ))}
              </g>
            )}
            <circle
              aria-hidden
              cx={geometry.now.x}
              cy={geometry.now.y}
              r={4}
              className="fill-series-volume"
            />
            <text
              aria-hidden
              x={geometry.now.x - 6}
              y={geometry.now.y - 8}
              textAnchor="end"
              className="fill-ink font-semibold"
            >
              {geometry.now.label}
            </text>
            {geometry.xLabels.map((label) => (
              <text
                key={label.label}
                aria-hidden
                x={label.x}
                y={geometry.height - 8}
                textAnchor={label.anchor}
                className="fill-ink-muted"
              >
                {label.label}
              </text>
            ))}
            {geometry.weeks.map((week, index) => (
              <rect
                key={week.point.weekStart}
                role="img"
                aria-label={describe(week.point)}
                {...roving.itemProps(index)}
                x={week.x}
                y={geometry.top}
                width={week.width}
                height={geometry.height - geometry.top - geometry.bottom}
                className={cn(
                  "fill-transparent outline-none focus-visible:stroke-brand",
                  roving.shown === index &&
                    "fill-[color-mix(in_oklab,var(--color-ink)_6%,transparent)]",
                )}
                strokeWidth={2}
              />
            ))}
          </svg>
        )}
      </div>
      <Readout
        id="storage-readout"
        text={shownWeek ? describe(shownWeek) : null}
        idle="Point at a week or tab to the chart and use the arrow keys to read each week."
      />
      <ChartDetails summary="Stored payload per week as a table">
        <table className="aw-table aw-dense">
          <caption className="sr-only">
            Report payload stored per week, measured
          </caption>
          <thead>
            <tr>
              <th scope="col">Week starting (UTC)</th>
              <th scope="col">Stored that week</th>
              <th scope="col">Stored in all by its end</th>
            </tr>
          </thead>
          <tbody>
            {points.map((point) => (
              <tr key={point.weekStart}>
                <th scope="row">{dayLabel(point.weekStart)}</th>
                <td>{bytesWords(point.added)}</td>
                <td>{bytesWords(point.cumulative)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </ChartDetails>
    </div>
  );
}
