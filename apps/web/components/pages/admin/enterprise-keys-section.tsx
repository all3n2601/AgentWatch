import { UnavailableState } from "@/components/widgets/state-views";
import { loadEnterpriseKeys } from "@/lib/admin-data-server";
import { KeyTable } from "./key-table";

/** The enterprise's SDK keys (prefix only) with revoke. Reads on the server. */
export async function EnterpriseKeysSection({
  enterpriseId,
}: {
  enterpriseId: string;
}) {
  const result = await loadEnterpriseKeys(enterpriseId);
  if (result.status === "unavailable")
    return (
      <UnavailableState
        title="SDK keys unavailable"
        reason={`${result.message} This is not the same as having no keys.`}
      />
    );
  return <KeyTable keys={result.data} />;
}
