import { EmptyState, UnavailableState } from "@/components/widgets/state-views";
import { loadAdminKeysView } from "@/lib/admin-keys-server";
import { STALE_AFTER_DAYS, type AdminKeysView } from "@/lib/admin-keys-view";
import {
  keyUsageBuckets,
  labelled,
  weekEndingLabels,
} from "@/lib/admin-chart-data";
import { NEW_WEEKS, weeklyCounts } from "@/lib/admin-weekly-counts";
import { BarsChart } from "@/components/charts/admin-charts";
import { ChartPanel, summaryOf } from "../chart-panel";
import { formatCount, plural } from "@/lib/analysis-format";
import { AdminAlert } from "../admin-alert";
import {
  BigFigure,
  Legend,
  SplitBar,
  SummaryCell,
  SummaryPanel,
} from "../list/summary-parts";
import { AdminKeysBrowser } from "./admin-keys-browser";

function KeysSummary({ view, asOf }: { view: AdminKeysView; asOf: string }) {
  const { totals } = view;
  const created = weeklyCounts(
    view.rows.map((row) => row.createdAt),
    asOf,
  );
  const status = [
    { label: "Active", value: totals.active, swatch: "bg-brand-strong" },
    { label: "Revoked", value: totals.revoked, swatch: "bg-danger-solid" },
  ];
  const usage = [
    {
      label: "In use",
      value: totals.active - totals.stale,
      swatch: "bg-brand-strong",
    },
    {
      label: `Idle ${STALE_AFTER_DAYS}+ days`,
      value: totals.idle,
      swatch: "bg-warning-solid",
    },
    { label: "Never used", value: totals.neverUsed, swatch: "bg-ink-subtle" },
  ];
  return (
    <SummaryPanel label="SDK key summary" columns={3} density="compact">
      <SummaryCell
        title="SDK keys"
        aside={`${formatCount(totals.active + totals.revoked)} in total`}
      >
        <SplitBar segments={status} />
        <Legend items={status} />
      </SummaryCell>
      <SummaryCell title="Usage" aside="active keys">
        <SplitBar segments={usage} />
        <Legend items={usage} />
      </SummaryCell>
      <SummaryCell title="New keys" aside={`last ${NEW_WEEKS} weeks`}>
        <div className="flex items-center justify-between gap-3">
          <BigFigure value={formatCount(created.total)} caption="created" />
        </div>
      </SummaryCell>
    </SummaryPanel>
  );
}

/** Names the enterprises whose keys could not be read and says they are not in the figures. */
function UnreadableKeys({ view }: { view: AdminKeysView }) {
  const count = view.unreadable.length;
  return (
    <AdminAlert tone="warning" role="status">
      The SDK keys of {plural(count, "enterprise")} could not be read:{" "}
      {view.unreadable.map((enterprise) => enterprise.name).join(", ")}. Their
      keys are not in the figures or the table below. This is not the same as
      having no keys.
    </AdminAlert>
  );
}

function CreatorsUnknown() {
  return (
    <AdminAlert tone="warning" role="status">
      The users could not be read, so who created each key is shown as Unknown.
    </AdminAlert>
  );
}

/** The summary figures, the notices and the filterable key table. Reads on the server. */
export async function AdminKeysBody() {
  const result = await loadAdminKeysView();
  if (result.status === "unavailable")
    return (
      <UnavailableState
        title="SDK keys unavailable"
        reason={`${result.message} This is not the same as having no keys.`}
      />
    );
  const view = result.data;
  const asOf = new Date().toISOString();
  const perWeek = labelled(
    weekEndingLabels(asOf, NEW_WEEKS),
    weeklyCounts(
      view.rows.map((row) => row.createdAt),
      asOf,
    ).weeks,
  );
  const usage = keyUsageBuckets(view.rows, asOf);
  return (
    <div className="space-y-4">
      <KeysSummary view={view} asOf={asOf} />
      {view.rows.length > 0 && (
        <div className="grid gap-4 md:grid-cols-2">
          <ChartPanel
            id="keys-new-chart"
            title="New keys per week"
            note="Keys created in each of the last 12 weeks, the newest on the right."
            summary={`New keys per week, oldest first, by week ending: ${summaryOf(perWeek)}.`}
          >
            <BarsChart label="New keys per week" items={perWeek} height={150} />
          </ChartPanel>
          <ChartPanel
            id="keys-usage-chart"
            delay={90}
            title="When active keys were last used"
            note="Active keys only, by how long ago the worker last saw each used. A key never used is its own bar."
            summary={`Active keys by when they were last used: ${summaryOf(usage)}.`}
          >
            <BarsChart
              label="Active keys by time since last use"
              items={usage}
              neutralLast
              height={150}
            />
          </ChartPanel>
        </div>
      )}
      {(view.unreadable.length > 0 || !view.creatorsResolved) && (
        <div className="space-y-2">
          {view.unreadable.length > 0 && <UnreadableKeys view={view} />}
          {!view.creatorsResolved && <CreatorsUnknown />}
        </div>
      )}
      {view.rows.length === 0 ? (
        <EmptyState
          title="No SDK keys yet"
          detail={
            view.unreadable.length > 0
              ? "None of the enterprises that could be read has a key."
              : "Members create keys from their Settings page."
          }
        />
      ) : (
        <>
          <p className="text-[13px] text-ink-muted">
            Visible prefixes only; a key&apos;s secret is shown once, when it is
            created, and is never listed. Stale means an active key that was
            never used or was last used {STALE_AFTER_DAYS} or more days ago.
          </p>
          <AdminKeysBrowser
            rows={view.rows}
            totals={view.totals}
            enterprises={view.enterprises}
          />
        </>
      )}
    </div>
  );
}
