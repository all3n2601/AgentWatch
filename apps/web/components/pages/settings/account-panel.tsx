import { KeyValueList } from "@/components/widgets/evidence-lists";
import type { AccountDetails } from "@/lib/account-summary";

/** Who is signed in and which enterprise they belong to; read-only. */
export function AccountPanel({ account }: { account: AccountDetails }) {
  return (
    <KeyValueList
      items={[
        {
          id: "email",
          label: "Email",
          value: <span className="break-all">{account.email}</span>,
        },
        { id: "role", label: "Role", value: account.roleLabel },
        {
          id: "enterprise",
          label: "Enterprise",
          value: (
            <span className="[overflow-wrap:anywhere]">
              {account.enterpriseName ?? "None"}
            </span>
          ),
          status: account.enterpriseStatus
            ? {
                label:
                  account.enterpriseStatus === "active"
                    ? "Active"
                    : "Suspended",
                tone:
                  account.enterpriseStatus === "active" ? "success" : "warning",
              }
            : undefined,
        },
      ]}
    />
  );
}
