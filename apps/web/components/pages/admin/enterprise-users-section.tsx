import { UnavailableState } from "@/components/widgets/state-views";
import { loadEnterpriseUsers } from "@/lib/admin-data-server";
import { UserTable } from "./user-table";

/** The enterprise's users with their actions. Reads on the server. */
export async function EnterpriseUsersSection({
  enterpriseId,
}: {
  enterpriseId: string;
}) {
  const result = await loadEnterpriseUsers(enterpriseId);
  if (result.status === "unavailable")
    return (
      <UnavailableState
        title="Users unavailable"
        reason={`${result.message} This is not the same as having no users.`}
      />
    );
  return <UserTable users={result.data} />;
}
