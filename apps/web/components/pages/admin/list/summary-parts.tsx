import type { ReactNode } from "react";
import { GlassPanel } from "@/components/ui/glass-panel";
import { formatCount } from "@/lib/analysis-format";
import { cn } from "@/lib/utils";

// The pieces of the joined summary panel at the top of the platform-admin pages: one glass
// panel divided into cells, each with a title, a figure and a small bar or legend.

const COLUMNS = {
  // Stacked cells, for a summary that shares a row with charts (see `ListTopRow`).
  1: "divide-y divide-line",
  3: "lg:grid-cols-3 divide-y divide-line lg:divide-x lg:divide-y-0",
  4: "lg:grid-cols-4 divide-y divide-line lg:divide-x lg:divide-y-0",
} as const;

/** One glass panel divided into `columns` cells; stacked with dividers when narrow. */
export function SummaryPanel({
  label,
  columns,
  density = "default",
  children,
}: {
  /** Names the region, e.g. "Platform summary". */
  label: string;
  columns: keyof typeof COLUMNS;
  /** "compact" shrinks the cells' titles and figures; the cells read it through the group. */
  density?: "default" | "compact";
  children: ReactNode;
}) {
  return (
    <GlassPanel
      as="section"
      aria-label={label}
      data-density={density}
      padding="sm"
      className={cn("group/summary grid gap-0", COLUMNS[columns])}
    >
      {children}
    </GlassPanel>
  );
}

export function SummaryCell({
  title,
  aside,
  stacked = false,
  children,
}: {
  title: string;
  aside: string;
  /** The cell sits above or below another in a one-column panel, so it keeps its side padding. */
  stacked?: boolean;
  children: ReactNode;
}) {
  return (
    <div
      className={cn(
        "min-w-0 space-y-1.5 px-1",
        stacked ? "py-2 first:pt-0 last:pb-0" : "py-3 lg:px-5 lg:py-1",
      )}
    >
      <div className="flex items-baseline justify-between gap-2">
        <h2 className="text-base font-semibold text-ink group-data-[density=compact]/summary:text-sm">
          {title}
        </h2>
        <span className="text-xs text-ink-muted">{aside}</span>
      </div>
      {children}
    </div>
  );
}

const ROW_COLUMNS = {
  1: "xl:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]",
  2: "xl:grid-cols-[minmax(0,1.25fr)_repeat(2,minmax(0,1fr))]",
  3: "xl:grid-cols-[minmax(0,1.1fr)_repeat(3,minmax(0,1fr))]",
} as const;

/**
 * The top of a platform-admin list page in one row: the summary on the left and one compact
 * chart card per child, instead of a summary strip with a row of charts under it. Narrower than
 * the xl breakpoint the summary takes a row of its own above the charts.
 */
export function ListTopRow({
  chartCount,
  summary,
  children,
}: {
  chartCount: keyof typeof ROW_COLUMNS;
  summary: ReactNode;
  children: ReactNode;
}) {
  return (
    <div
      className={cn(
        "grid gap-3 md:grid-cols-2 fit:shrink-0",
        ROW_COLUMNS[chartCount],
      )}
    >
      <div className="md:col-span-2 xl:col-span-1 [&>*]:h-full">{summary}</div>
      {children}
    </div>
  );
}

export function Legend({
  items,
}: {
  items: { label: string; value: number; swatch: string }[];
}) {
  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-[13px] text-ink-muted">
      {items.map((item) => (
        <li key={item.label} className="inline-flex items-center gap-1.5">
          <i aria-hidden className={cn("size-2.5 rounded-full", item.swatch)} />
          {item.label}{" "}
          <strong className="font-semibold text-ink tabular-nums">
            {formatCount(item.value)}
          </strong>
        </li>
      ))}
    </ul>
  );
}

/**
 * A bar split into the legend's shares. It is decoration: the legend beside it carries the
 * numbers, so the bar is hidden from assistive technology.
 */
export function SplitBar({
  segments,
}: {
  segments: { value: number; swatch: string }[];
}) {
  const total = segments.reduce((sum, segment) => sum + segment.value, 0);
  return (
    <div
      aria-hidden
      className="mt-2 flex h-2.5 overflow-hidden rounded-full bg-line"
    >
      {segments.map((segment, index) => (
        <div
          key={index}
          className={segment.swatch}
          style={{
            width: `${total === 0 ? 0 : (segment.value / total) * 100}%`,
          }}
        />
      ))}
    </div>
  );
}

export function BigFigure({
  value,
  caption,
}: {
  value: string;
  caption: string;
}) {
  return (
    <div className="flex items-baseline gap-2">
      <span className="text-3xl font-semibold tracking-tight text-ink tabular-nums group-data-[density=compact]/summary:text-2xl">
        {value}
      </span>
      <span className="text-[13px] text-ink-muted">{caption}</span>
    </div>
  );
}

const SPARK_HEIGHT_PX = 36;

/** Small bars, oldest first; the numbers are read out for assistive technology. */
export function Sparkbars({
  values,
  label,
  className,
}: {
  values: readonly number[];
  /** What the bars count, e.g. "Runs per week, oldest first". */
  label: string;
  className?: string;
}) {
  const busiest = Math.max(1, ...values);
  return (
    <>
      <span
        aria-hidden
        className={cn("flex items-end gap-1", className)}
        style={{ height: SPARK_HEIGHT_PX }}
      >
        {values.map((value, index) => (
          <i
            key={index}
            className="block w-1.5 rounded-sm bg-brand-strong"
            style={{
              height: `${Math.max(2, (value / busiest) * SPARK_HEIGHT_PX)}px`,
            }}
          />
        ))}
      </span>
      <span className="sr-only">
        {label}: {values.map(formatCount).join(", ")}.
      </span>
    </>
  );
}
