"use client";

import * as React from "react";
import type { LucideIcon } from "lucide-react";
import { InfoTip } from "@/components/ui/info-tip";
import { plural } from "@/lib/analysis-format";
import { runsTrend } from "@/lib/runs-trend";
import type { RunState } from "@/lib/unified-runs";
import { cn } from "@/lib/utils";

export type RunsSummaryItem = {
  id: string;
  icon: LucideIcon;
  /** Colours the icon only; the words carry the meaning. */
  tone?: "success" | "warning" | "info";
  value: string;
  label: string;
};

const ICON_TONE = {
  success: "text-success",
  warning: "text-warning",
  info: "text-info",
} as const;

const SEGMENTS = [
  { key: "done", label: "done", colour: "bg-brand-strong" },
  { key: "attention", label: "need attention", colour: "bg-warning-solid" },
  { key: "progress", label: "in progress", colour: "bg-info-solid" },
] as const;

/** The tile shape of the filter row above: glass, 48 px tall, rounded. */
const TILE =
  "glass-raised flex h-12 min-w-0 items-center gap-2.5 rounded-2xl px-4 text-[15px] text-ink";

/**
 * The Runs page's summary as one row of tiles the size of the filter tiles above it: the counts
 * for the runs the filters leave, then runs per day as a strip of stacked bars (done, needs
 * attention, in progress; a quiet day is a gap). The counts are the same ones as before; the
 * strip is also written out for a screen reader.
 */
export function RunsSummaryRow({
  items,
  rows,
}: {
  items: readonly RunsSummaryItem[];
  rows: readonly { at: string; state: RunState }[];
}) {
  const trend = React.useMemo(() => runsTrend(rows), [rows]);
  const totals = trend.days.map(
    (_, i) => trend.done[i] + trend.attention[i] + trend.progress[i],
  );
  const busiest = Math.max(1, ...totals);
  const summary = trend.days
    .map(
      (day, i) =>
        `${day}: ${trend.done[i]} done, ${trend.attention[i]} need attention, ${trend.progress[i]} in progress`,
    )
    .join("; ");
  return (
    <section aria-label="Loaded runs matching the filters">
      <ul className="grid grid-cols-2 items-center gap-2 md:flex md:flex-wrap">
        {items.map((item, index) => (
          // The first label ("of 28 loaded match") is the longest, so its tile is wider.
          <li
            key={item.id}
            className={cn(
              TILE,
              index === 0
                ? "md:min-w-52 md:flex-[1.6]"
                : "md:min-w-36 md:flex-1",
            )}
          >
            <item.icon
              aria-hidden
              className={cn(
                "size-5 shrink-0",
                item.tone ? ICON_TONE[item.tone] : "text-ink",
              )}
            />
            <span className="min-w-0 truncate">
              <strong className="font-semibold tabular-nums">
                {item.value}
              </strong>{" "}
              {item.label}
            </span>
          </li>
        ))}
        {trend.days.length > 0 && (
          <li
            className={cn(TILE, "col-span-2 md:min-w-60 md:flex-[1.6]")}
            aria-label="Runs per day"
          >
            <span className="shrink-0 text-sm font-medium text-ink-muted">
              Runs per day
            </span>
            <div
              aria-hidden
              className="flex h-8 min-w-0 flex-1 items-end justify-end gap-1"
            >
              {trend.days.map((day, i) => (
                <div
                  key={day}
                  title={`${day}: ${plural(totals[i], "run")}`}
                  className="flex w-3 flex-col-reverse overflow-hidden rounded-sm bg-bar-track/60"
                  style={{
                    height: `${Math.max(8, (totals[i] / busiest) * 100)}%`,
                  }}
                >
                  {SEGMENTS.map((segment) => (
                    <span
                      key={segment.key}
                      className={segment.colour}
                      style={{
                        height: `${totals[i] === 0 ? 0 : (trend[segment.key][i] / totals[i]) * 100}%`,
                      }}
                    />
                  ))}
                </div>
              ))}
            </div>
            <InfoTip label="About runs per day" className="shrink-0">
              Runs that match the filters, by the UTC day each entered the store
              (not when it started), the newest on the right. Green is done,
              amber needs attention, grey-blue is in progress. A quiet day is a
              short bar.
              {trend.older > 0 &&
                ` ${plural(trend.older, "older run")} not drawn.`}
            </InfoTip>
            <span className="sr-only">
              Runs per day, oldest first. {summary}.
            </span>
          </li>
        )}
      </ul>
    </section>
  );
}
