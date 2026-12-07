"use client";

import * as React from "react";
import { StackedBarsChart } from "@/components/charts/admin-charts";
import { GlassPanel, PanelHeader } from "@/components/ui/glass-panel";
import { InfoTip } from "@/components/ui/info-tip";
import { plural } from "@/lib/analysis-format";
import { runsTrend } from "@/lib/runs-trend";
import type { RunState } from "@/lib/unified-runs";

/**
 * Runs per day for the runs that match the filters, split into done, needs attention and in
 * progress. It reads the same rows as the list under it, so it narrows with the filters; its
 * numbers are also written as text for a screen reader.
 */
export function RunsTrendPanel({
  rows,
}: {
  rows: readonly { at: string; state: RunState }[];
}) {
  const trend = React.useMemo(() => runsTrend(rows), [rows]);
  if (trend.days.length === 0) return null;
  const summary = trend.days
    .map(
      (day, i) =>
        `${day}: ${trend.done[i]} done, ${trend.attention[i]} need attention, ${trend.progress[i]} in progress`,
    )
    .join("; ");
  const chart = {
    labels: trend.days,
    series: [
      { name: "Done", data: trend.done, tone: "success" as const },
      {
        name: "Need attention",
        data: trend.attention,
        tone: "warning" as const,
      },
      { name: "In progress", data: trend.progress, tone: "info" as const },
    ],
  };
  // The chart's own legend is off so the card stays one short row; this key stands in for it.
  const key = [
    { name: "Done", colour: "text-brand" },
    { name: "Need attention", colour: "text-warning" },
    { name: "In progress", colour: "text-info" },
  ];
  return (
    <GlassPanel
      as="section"
      aria-labelledby="runs-trend-heading"
      padding="sm"
      className="aw-rise min-w-0"
    >
      <PanelHeader
        compact
        title="Runs per day"
        titleId="runs-trend-heading"
        className="!mb-1"
        actions={
          <>
            <ul
              aria-hidden
              className="mr-1 flex flex-wrap gap-x-3 text-xs text-ink-muted"
            >
              {key.map((item) => (
                <li key={item.name} className="flex items-center gap-1.5">
                  <span
                    className={`size-2 rounded-full bg-current ${item.colour}`}
                  />
                  {item.name}
                </li>
              ))}
            </ul>
            <InfoTip label="About runs per day">
              Runs that match the filters, by the UTC day each entered the store
              (not when it started). A quiet day is drawn at zero.
              {trend.older > 0 &&
                ` ${plural(trend.older, "older run")} not drawn.`}
            </InfoTip>
          </>
        }
      />
      <StackedBarsChart label="Runs per day" height={150} compact {...chart} />
      <p className="sr-only">Runs per day, oldest first. {summary}.</p>
    </GlassPanel>
  );
}
