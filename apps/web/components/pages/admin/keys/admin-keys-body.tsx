import { EmptyState, UnavailableState } from "@/components/widgets/state-views";
import { loadAdminKeysView } from "@/lib/admin-keys-server";
import { STALE_AFTER_DAYS, type AdminKeysView } from "@/lib/admin-keys-view";
import { formatCount, plural } from "@/lib/analysis-format";
import { AdminAlert } from "../admin-alert";
import { AdminSection } from "../admin-section";
import { FigureGrid, type Figure } from "../analysis/analysis-parts";
import { AdminKeysBrowser } from "./admin-keys-browser";

export function keyFigures({ totals }: AdminKeysView): Figure[] {
  return [
    {
      id: "active",
      value: formatCount(totals.active),
      label: totals.active === 1 ? "active SDK key" : "active SDK keys",
    },
    {
      id: "never-used",
      value: formatCount(totals.neverUsed),
      label: "active keys never used",
    },
    {
      id: "idle",
      value: formatCount(totals.idle),
      label: `active keys last used ${STALE_AFTER_DAYS} or more days ago`,
    },
    {
      id: "revoked",
      value: formatCount(totals.revoked),
      label: totals.revoked === 1 ? "revoked key" : "revoked keys",
    },
  ];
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
  return (
    <div className="space-y-6">
      <div className="space-y-2">
        <FigureGrid figures={keyFigures(view)} label="SDK key summary" />
        {view.unreadable.length > 0 && <UnreadableKeys view={view} />}
        {!view.creatorsResolved && <CreatorsUnknown />}
      </div>
      <AdminSection
        id="all-keys"
        title="All SDK keys"
        description={`Visible prefixes only; a key's secret is shown once, when it is created, and is never listed. Stale means an active key that was never used or was last used ${STALE_AFTER_DAYS} or more days ago.`}
      >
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
          <AdminKeysBrowser rows={view.rows} enterprises={view.enterprises} />
        )}
      </AdminSection>
    </div>
  );
}
