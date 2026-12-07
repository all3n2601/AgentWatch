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
  Legend,
  ListTopRow,
  SplitBar,
  SummaryCell,
  SummaryPanel,
} from "./list/summary-parts";

function EnterpriseSummary({ totals }: { totals: EnterpriseListTotals }) {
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
    <SummaryPanel label="Enterprise summary" columns={1} density="compact">
      <SummaryCell
        stacked
        title="Enterprises"
        aside={`${formatCount(totals.total)} in total`}
      >
        <SplitBar segments={status} />
        <Legend items={status} />
      </SummaryCell>
      <SummaryCell
        stacked
        title="Recording"
        aside={`runs in the last ${RECORDING_WINDOW_DAYS} days`}
      >
        <SplitBar segments={recording} />
        <Legend items={recording} />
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
    <div className="space-y-3 fit:flex fit:h-full fit:min-h-0 fit:flex-col fit:gap-3 fit:space-y-0">
      <ListTopRow
        chartCount={gpus.length > 0 ? 3 : 2}
        summary={<EnterpriseSummary totals={totals} />}
      >
        <ChartPanel
          compact
          id="enterprises-new-chart"
          title="New enterprises per week"
          note={`${formatCount(created.total)} created in the last ${NEW_WEEKS} weeks, the newest week on the right.`}
          summary={`New enterprises per week, oldest first, by week ending: ${summaryOf(perWeek)}.`}
        >
          <BarsChart
            compact
            label="New enterprises per week"
            items={perWeek}
            height={96}
          />
        </ChartPanel>
        <ChartPanel
          compact
          id="enterprises-recency-chart"
          delay={90}
          title="When enterprises last recorded a run"
          note="Every enterprise once, by how long ago its newest run was. An enterprise with no run is its own bar."
          summary={`Enterprises by when they last recorded a run: ${summaryOf(recency)}.`}
        >
          <BarsChart
            compact
            label="Enterprises by time since their last run"
            items={recency}
            neutralLast
            height={96}
          />
        </ChartPanel>
        {gpus.length > 0 && (
          <ChartPanel
            compact
            id="enterprises-gpus-chart"
            title="Declared GPUs by enterprise"
            delay={180}
            note="Declared by an admin when the enterprise was set up, not measured. An enterprise that declared none is left out."
            summary={`Declared GPUs by enterprise: ${summaryOf(gpus)}.`}
          >
            <BarsChart
              compact
              label="Declared GPUs by enterprise"
              items={gpus}
              horizontal
              height={Math.min(110, Math.max(96, gpus.length * 20 + 12))}
            />
          </ChartPanel>
        )}
      </ListTopRow>
      <EnterpriseBrowser rows={rows} totals={totals} />
    </div>
  );
}
