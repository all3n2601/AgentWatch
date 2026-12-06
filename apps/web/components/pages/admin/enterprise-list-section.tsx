import { EmptyState, UnavailableState } from "@/components/widgets/state-views";
import { loadEnterpriseList } from "@/lib/admin-data-server";
import {
  RECORDING_WINDOW_DAYS,
  enterpriseListRows,
  enterpriseListTotals,
  type EnterpriseListTotals,
} from "@/lib/admin-enterprise-list-view";
import { NEW_WEEKS, weeklyCounts } from "@/lib/admin-weekly-counts";
import { formatCount } from "@/lib/analysis-format";
import { EnterpriseBrowser } from "./enterprise-browser";
import {
  BigFigure,
  Legend,
  Sparkbars,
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
          <Sparkbars
            values={created.weeks}
            label="Enterprises created per week, oldest first"
          />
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
  return (
    <div className="space-y-4">
      <EnterpriseSummary
        totals={totals}
        created={weeklyCounts(
          result.data.map((row) => row.createdAt),
          asOf,
        )}
      />
      <EnterpriseBrowser rows={rows} totals={totals} />
    </div>
  );
}
