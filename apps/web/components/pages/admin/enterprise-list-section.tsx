import { EmptyState, UnavailableState } from "@/components/widgets/state-views";
import { loadEnterpriseList } from "@/lib/admin-data-server";
import {
  RECORDING_WINDOW_DAYS,
  enterpriseListRows,
  enterpriseListTotals,
  type EnterpriseListTotals,
} from "@/lib/admin-enterprise-list-view";
import {
  gpusByEnterprise,
  labelled,
  recencyBuckets,
  weekEndingLabels,
} from "@/lib/admin-chart-data";
import { NEW_WEEKS, weeklyCounts } from "@/lib/admin-weekly-counts";
import { formatCount } from "@/lib/analysis-format";
import { BarsChart } from "@/components/charts/admin-charts";
import { ChartPanel, summaryOf } from "./chart-panel";
import { EnterpriseBrowser } from "./enterprise-browser";
import {
  BigFigure,
  Legend,
  SplitBar,
  SummaryCell,
  SummaryPanel,
} from "./list/summary-parts";

function EnterpriseSummary({
  totals,
  created,
}: {
  totals: EnterpriseListTotals;
  created: ReturnType<typeof weeklyCounts>;
}) {
  const status = [
    { label: "Active", value: totals.active, swatch: "bg-brand-strong" },
    { label: "Suspended", value: totals.suspended, swatch: "bg-warning-solid" },
  ];
  const recording = [
    { label: "Recording", value: totals.recording, swatch: "bg-brand-strong" },
    { label: "Quiet", value: totals.quiet, swatch: "bg-warning-solid" },
    {
      label: "Never recorded",
      value: totals.neverRecorded,
      swatch: "bg-ink-subtle",
    },
  ];
  return (
    <SummaryPanel label="Enterprise summary" columns={3} density="compact">
      <SummaryCell
        title="Enterprises"
        aside={`${formatCount(totals.total)} in total`}
      >
        <SplitBar segments={status} />
        <Legend items={status} />
      </SummaryCell>
      <SummaryCell
        title="Recording"
        aside={`runs in the last ${RECORDING_WINDOW_DAYS} days`}
      >
        <SplitBar segments={recording} />
        <Legend items={recording} />
      </SummaryCell>
      <SummaryCell title="New enterprises" aside={`last ${NEW_WEEKS} weeks`}>
        <div className="flex items-center justify-between gap-3">
          <BigFigure value={formatCount(created.total)} caption="created" />
        </div>
      </SummaryCell>
    </SummaryPanel>
  );
}

/** The summary and the enterprise browser, or an honest empty or unavailable state. */
export async function EnterpriseListSection() {
  const result = await loadEnterpriseList();
  if (result.status === "unavailable")
    return (
      <UnavailableState
        title="Enterprises unavailable"
        reason={`${result.message} This is not the same as having no enterprises.`}
      />
    );
  if (result.data.length === 0)
    return (
      <EmptyState
        title="No enterprises yet"
        detail="Create the first enterprise below, then invite its first member."
      />
    );
  const asOf = new Date().toISOString();
  const rows = enterpriseListRows(result.data, asOf);
  const totals = enterpriseListTotals(rows);
  const created = weeklyCounts(
    result.data.map((row) => row.createdAt),
    asOf,
  );
  const perWeek = labelled(weekEndingLabels(asOf, NEW_WEEKS), created.weeks);
  const recency = recencyBuckets(result.data, asOf);
  const gpus = gpusByEnterprise(rows);
  return (
    <div className="space-y-4">
      <EnterpriseSummary totals={totals} created={created} />
      <div
        className={
          gpus.length > 0
            ? "grid gap-4 md:grid-cols-2 xl:grid-cols-3"
            : "grid gap-4 md:grid-cols-2"
        }
      >
        <ChartPanel
          id="enterprises-new-chart"
          title="New enterprises per week"
          note="Created in each of the last 12 weeks, the newest on the right."
          summary={`New enterprises per week, oldest first, by week ending: ${summaryOf(perWeek)}.`}
        >
          <BarsChart
            label="New enterprises per week"
            items={perWeek}
            height={86}
          />
        </ChartPanel>
        <ChartPanel
          id="enterprises-recency-chart"
          delay={90}
          title="When enterprises last recorded a run"
          note="Every enterprise once, by how long ago its newest run was. An enterprise with no run is its own bar."
          summary={`Enterprises by when they last recorded a run: ${summaryOf(recency)}.`}
        >
          <BarsChart
            label="Enterprises by time since their last run"
            items={recency}
            neutralLast
            height={86}
          />
        </ChartPanel>
        {gpus.length > 0 && (
          <ChartPanel
            id="enterprises-gpus-chart"
            title="Declared GPUs by enterprise"
            delay={180}
            note="Declared by an admin when the enterprise was set up, not measured. An enterprise that declared none is left out."
            summary={`Declared GPUs by enterprise: ${summaryOf(gpus)}.`}
          >
            <BarsChart
              label="Declared GPUs by enterprise"
              items={gpus}
              horizontal
              height={Math.min(150, Math.max(86, gpus.length * 22 + 14))}
            />
          </ChartPanel>
        )}
      </div>
      <EnterpriseBrowser rows={rows} totals={totals} />
    </div>
  );
}
