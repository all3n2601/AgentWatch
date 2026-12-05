import { EmptyState, UnavailableState } from "@/components/widgets/state-views";
import { loadEnterpriseList } from "@/lib/admin-data-server";
import { EnterpriseTable } from "./enterprise-table";

/** The enterprises table, or an honest empty or unavailable state. Reads on the server. */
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
  return <EnterpriseTable enterprises={result.data} />;
}
