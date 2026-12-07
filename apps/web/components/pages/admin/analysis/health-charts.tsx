import { BarsChart, DonutChart } from "@/components/charts/admin-charts";
import type { CustomerHealth, HealthTone } from "@/lib/admin-analysis-schema";
import {
  companiesRecordingPerWeek,
  timeToFirstRun,
} from "@/lib/admin-chart-data";
import type { DonutSlice } from "@/lib/admin-chart-options";
import { plural } from "@/lib/analysis-format";
import { ChartPanel, summaryOf } from "../chart-panel";

// Three charts that sit above the existing tables on the Customer health tabs. Each plots only
// rows the analysis already holds, and its numbers are also written out for a screen reader.

const SLICES: Record<HealthTone, Pick<DonutSlice, "label" | "tone">> = {
  help: { label: "Needs help now", tone: "danger" },
  watch: { label: "Watch", tone: "warning" },
  ok: { label: "Healthy", tone: "success" },
  wait: { label: "Nothing to do yet", tone: "neutral" },
};

/** How many companies are in each status. */
export function StatusMixPanel({
  counts,
  fill = false,
}: {
  counts: Record<HealthTone, number>;
  /** Fill a tall, narrow cell: the ring takes the height and the legend goes under it. */
  fill?: boolean;
}) {
  const slices: DonutSlice[] = (Object.keys(SLICES) as HealthTone[]).map(
    (tone) => ({ ...SLICES[tone], value: counts[tone] }),
  );
  const total = slices.reduce((sum, slice) => sum + slice.value, 0);
  return (
    <ChartPanel
      fill={fill}
      className={fill ? undefined : "lg:max-w-xl"}
      id="health-status-chart"
      title="Companies by status"
      note={`${plural(total, "company", "companies")}, each in the one status the worker judged.`}
      summary={`Companies by status: ${summaryOf(slices)}.`}
    >
      <DonutChart
        label="Companies by status"
        slices={slices}
        height={fill ? "fill" : 112}
        stacked={fill}
      />
    </ChartPanel>
  );
}

/** How long companies took to make their first run after being created. */
export function TimeToFirstRunPanel({ health }: { health: CustomerHealth }) {
  const items = timeToFirstRun(health);
  return (
    <ChartPanel
      id="health-first-run-chart"
      title="Time from creation to first run"
      note="Each company once. No run yet is its own bar, not a long wait."
      summary={`Companies by time from creation to first run: ${summaryOf(items)}.`}
    >
      <BarsChart
        label="Companies by time from creation to first run"
        items={items}
        neutralLast
        height={84}
      />
    </ChartPanel>
  );
}

/** How many companies recorded a run in each of the worker's five weeks. */
export function RecordingPerWeekPanel({ health }: { health: CustomerHealth }) {
  const items = companiesRecordingPerWeek(health);
  return (
    <ChartPanel
      id="health-recording-chart"
      title="Companies recording each week"
      note={`Companies with a run in each week, of ${plural(health.enterprises.length, "company", "companies")}. A week is ${plural(health.thresholds.week_days, "day")} ending now.`}
      summary={`Companies with a run, by week, oldest first: ${summaryOf(items)}.`}
    >
      <BarsChart
        label="Companies with a run in each week"
        items={items.map((item) => ({
          ...item,
          label: item.label.replace("Week ending ", ""),
        }))}
        height={84}
      />
    </ChartPanel>
  );
}
