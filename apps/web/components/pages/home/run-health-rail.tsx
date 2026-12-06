import {
  CircleCheck,
  CircleX,
  Hourglass,
  Layers,
  LoaderCircle,
  Percent,
} from "lucide-react";
import { BarsChart, DonutChart } from "@/components/charts/admin-charts";
import { ChartPanel, summaryOf } from "@/components/pages/admin/chart-panel";
import { KpiTile } from "@/components/enterprise/kpi-tile";
import { durationWords, plural } from "@/lib/analysis-format";
import { homeRail, type RailKpi } from "@/lib/live-home-rail";
import type { LiveOverview } from "@/lib/live-overview";
import { cn } from "@/lib/utils";

const KPI_ICON: Record<RailKpi["id"], React.ReactNode> = {
  runs: <Layers aria-hidden />,
  completed: <CircleCheck aria-hidden />,
  failed: <CircleX aria-hidden />,
  active: <LoaderCircle aria-hidden />,
  "failure-share": <Percent aria-hidden />,
  "queue-share": <Hourglass aria-hidden />,
};

/** Seconds as a plain length of time ("45 seconds", "3 minutes"), at least a second. */
const seconds = (value: number) => durationWords(Math.max(1000, value * 1000));

/**
 * How long the sampled steps waited against how long they ran, as two bars of one scale. Both
 * lengths are measured sums; the bars say nothing about cause, and a timing nobody measured
 * leaves its bar out instead of drawing it empty.
 */
function TimeSplit({
  queueSeconds,
  executionSeconds,
}: {
  queueSeconds: number | null;
  executionSeconds: number | null;
}) {
  const rows = [
    { label: "Waiting in queue", value: queueSeconds, tone: "bg-info-solid" },
    { label: "Executing", value: executionSeconds, tone: "bg-brand-strong" },
  ];
  const longest = Math.max(1, ...rows.map((row) => row.value ?? 0));
  return (
    <ul className="space-y-2.5">
      {rows.map((row) => (
        <li key={row.label} className="space-y-1">
          <div className="flex items-baseline justify-between gap-2 text-xs">
            <span className="font-medium text-ink">{row.label}</span>
            <span className="text-ink-muted tabular-nums">
              {row.value === null ? "not measured" : seconds(row.value)}
            </span>
          </div>
          <div aria-hidden className="h-2.5 rounded-full bg-bar-track">
            {row.value !== null && (
              <div
                className={cn("aw-grow h-full rounded-full", row.tone)}
                style={{
                  width: `${Math.max(2, (row.value / longest) * 100)}%`,
                }}
              />
            )}
          </div>
        </li>
      ))}
    </ul>
  );
}

/**
 * The run-health rail beside the 3D campus: six headline figures, how the runs ended, which
 * models ran them and where the steps' time went. Everything is read from the overview the Home
 * already holds; a figure that was not measured says so. On a screen that fits the page to the
 * window the rail scrolls inside itself.
 */
export function RunHealthRail({
  overview,
  className,
}: {
  overview: LiveOverview;
  className?: string;
}) {
  const rail = homeRail(overview);
  const outcomesTotal = rail.outcomes.reduce(
    (sum, slice) => sum + slice.value,
    0,
  );
  return (
    <section
      role="group"
      aria-label="Run health"
      tabIndex={0}
      className={cn(
        "min-w-0 space-y-3 rounded-2xl outline-none focus-visible:ring-[3px] focus-visible:ring-brand/40 fit:overflow-auto fit:pr-1",
        className,
      )}
    >
      <ul
        aria-label="Run figures"
        className="grid grid-cols-2 gap-2 sm:grid-cols-3 fit:grid-cols-2 min-[1500px]:fit:grid-cols-3"
      >
        {rail.kpis.map((kpi, index) => (
          <li key={kpi.id} className="min-w-0">
            <KpiTile
              icon={KPI_ICON[kpi.id]}
              label={kpi.label}
              value={kpi.value}
              unit={kpi.unit}
              decimals={kpi.unit === "%" ? 1 : 0}
              hint={kpi.hint}
              tone={kpi.tone}
              delay={index * 60}
            />
          </li>
        ))}
      </ul>
      <ChartPanel
        id="home-outcomes"
        title="How runs ended"
        delay={120}
        note="Every run in this selection once, by how it ended. A live run records whether it finished, not whether the task passed."
        summary={`How runs ended: ${summaryOf(rail.outcomes)}.`}
      >
        <DonutChart
          label="How runs ended"
          slices={rail.outcomes}
          height={outcomesTotal === 0 ? 110 : 150}
        />
      </ChartPanel>
      {rail.models.length > 1 && (
        <ChartPanel
          id="home-models"
          title="Runs per model"
          delay={180}
          note="Runs by the model label the SDK recorded; the selected model drives the figures above."
          summary={`Runs per model: ${summaryOf(rail.models)}.`}
        >
          <BarsChart
            label="Runs per model"
            items={rail.models}
            horizontal
            height={Math.min(170, rail.models.length * 28 + 20)}
          />
        </ChartPanel>
      )}
      <ChartPanel
        id="home-time"
        title="Where step time goes"
        delay={240}
        note="Measured seconds summed over the sampled runs' steps. Queue is delay before a step started; execution is wall time, not pure useful work."
        summary={`Step time: waiting ${rail.time.queueSeconds === null ? "not measured" : seconds(rail.time.queueSeconds)}, executing ${rail.time.executionSeconds === null ? "not measured" : seconds(rail.time.executionSeconds)}. ${plural(
          rail.stepTypes.reduce((n, t) => n + t.value, 0),
          "step",
        )} by type: ${summaryOf(rail.stepTypes)}.`}
      >
        <TimeSplit
          queueSeconds={rail.time.queueSeconds}
          executionSeconds={rail.time.executionSeconds}
        />
        {rail.stepTypes.length > 0 && (
          <div className="mt-3 border-t border-line pt-2">
            <p className="mb-1 text-xs font-medium text-ink-muted">
              Steps by type
            </p>
            <BarsChart
              label="Steps by type"
              items={rail.stepTypes}
              height={96}
            />
          </div>
        )}
      </ChartPanel>
    </section>
  );
}
