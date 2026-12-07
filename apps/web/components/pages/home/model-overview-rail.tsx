import {
  CircleCheck,
  CircleX,
  Database,
  Layers,
  ListChecks,
  TrendingUp,
} from "lucide-react";
import { BarsChart, DonutChart } from "@/components/charts/admin-charts";
import { KpiTile } from "@/components/enterprise/kpi-tile";
import { ChartPanel, summaryOf } from "@/components/pages/admin/chart-panel";
import type { ModelOverview } from "@/lib/model-overview";
import { modelRail, type ModelRailKpi } from "@/lib/model-overview-rail";
import { cn } from "@/lib/utils";

const KPI_ICON: Record<ModelRailKpi["id"], React.ReactNode> = {
  runs: <Layers aria-hidden />,
  steps: <ListChecks aria-hidden />,
  passed: <CircleCheck aria-hidden />,
  failed: <CircleX aria-hidden />,
  slowdown: <TrendingUp aria-hidden />,
  telemetry: <Database aria-hidden />,
};

/**
 * The rail beside the 3D campus on the dataset Home: six headline figures, how the runs ended and
 * where the steps went, in place of the callouts that sat over the scene and the evidence panel
 * under it. Everything is read from the overview the page already holds; a figure that cannot be
 * computed says so. On a screen that fits the page to the window the rail scrolls inside itself.
 */
export function ModelOverviewRail({
  overview,
  className,
}: {
  overview: ModelOverview;
  className?: string;
}) {
  const rail = modelRail(overview);
  return (
    <section
      role="group"
      aria-label="Model performance evidence"
      tabIndex={0}
      className={cn(
        "min-w-0 space-y-3 rounded-2xl outline-none focus-visible:ring-[3px] focus-visible:ring-brand/40 fit:overflow-auto fit:pr-1",
        className,
      )}
    >
      <ul
        aria-label="Model figures"
        className="grid grid-cols-2 gap-2 sm:grid-cols-3 fit:grid-cols-2 min-[1500px]:fit:grid-cols-3"
      >
        {rail.kpis.map((kpi, index) => (
          <li key={kpi.id} className="min-w-0">
            <KpiTile
              icon={KPI_ICON[kpi.id]}
              label={kpi.label}
              value={kpi.value}
              unit={kpi.unit}
              decimals={kpi.decimals}
              hint={kpi.hint}
              tone={kpi.tone}
              delay={index * 60}
            />
          </li>
        ))}
      </ul>
      <ChartPanel
        id="overview-outcomes"
        title="Run outcomes"
        delay={120}
        note={
          overview.runsWithoutModel > 0
            ? `Every run of this model once, by whether its task passed. ${overview.runsWithoutModel.toLocaleString("en-US")} coding and CPU runs without a model are excluded.`
            : "Every run of this model once, by whether its task passed."
        }
        summary={`Run outcomes: ${summaryOf(rail.outcomes)}.`}
      >
        <DonutChart
          label="Run outcomes"
          slices={rail.outcomes}
          height={rail.outcomes.every((slice) => slice.value === 0) ? 110 : 150}
        />
      </ChartPanel>
      <ChartPanel
        id="overview-call-types"
        title="Call types"
        delay={180}
        note="Steps by what they called: the model, a tool or retrieval."
        summary={`Call types, in steps: ${summaryOf(rail.callTypes)}.`}
      >
        <BarsChart
          label="Call types"
          items={rail.callTypes}
          horizontal
          height={Math.min(150, rail.callTypes.length * 28 + 20)}
        />
      </ChartPanel>
      {rail.resourceLabels.length > 0 && (
        <ChartPanel
          id="overview-resource-labels"
          title="Excess-wait labels"
          delay={240}
          note="Steps labelled with the resource their excess wait is attributed to; steps with no excess wait are left out."
          summary={`Excess-wait labels, in steps: ${summaryOf(rail.resourceLabels)}.`}
        >
          <BarsChart
            label="Excess-wait labels"
            items={rail.resourceLabels}
            horizontal
            height={Math.min(170, rail.resourceLabels.length * 28 + 20)}
          />
        </ChartPanel>
      )}
    </section>
  );
}
