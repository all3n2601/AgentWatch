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
}: {
  counts: Record<HealthTone, number>;
}) {
  const slices: DonutSlice[] = (Object.keys(SLICES) as HealthTone[]).map(
    (tone) => ({ ...SLICES[tone], value: counts[tone] }),
  );
  const total = slices.reduce((sum, slice) => sum + slice.value, 0);
  return (
    <ChartPanel
      className="lg:max-w-xl"
      id="health-status-chart"
      title="Companies by status"
      note={`${plural(total, "company", "companies")}, each in the one status the worker judged it to be.`}
      summary={`Companies by status: ${summaryOf(slices)}.`}
    >
      <DonutChart label="Companies by status" slices={slices} height={150} />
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
      note="Each company once. A company with no run yet is its own bar, not a long wait: its clock is still running."
      summary={`Companies by time from creation to first run: ${summaryOf(items)}.`}
    >
      <BarsChart
        label="Companies by time from creation to first run"
        items={items}
        neutralLast
        height={150}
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
      note={`Companies with at least one run in each week, out of ${plural(health.enterprises.length, "company", "companies")}. A week is ${plural(health.thresholds.week_days, "day")} ending at the analysis.`}
      summary={`Companies with a run, by week, oldest first: ${summaryOf(items)}.`}
    >
      <BarsChart
        label="Companies with a run in each week"
        items={items.map((item) => ({
          ...item,
          label: item.label.replace("Week ending ", ""),
        }))}
        height={150}
      />
    </ChartPanel>
  );
}
