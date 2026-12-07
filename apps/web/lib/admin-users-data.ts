import type { Loaded } from "./admin-data";
import type { AdminUser, IdentityApi, IdentityFailure } from "./identity-api";

// The Users page's data: every user of every enterprise, read through an injected client so
// tests can drive it. The users read is the page's evidence; the enterprise names only label
// it. A failed users read is `unavailable` (never an empty list), while a failed names read
// still lists the users and says the names are missing.

export type EnterpriseName = { enterpriseId: string; name: string };

export type AdminUsersData = {
  users: readonly AdminUser[];
  /** Null when the enterprise list could not be read; not the same as no enterprises. */
  enterprises: readonly EnterpriseName[] | null;
  /** Why the names are missing; null when they were read. */
  namesMessage: string | null;
};

function failureAdvice(failure: IdentityFailure): string {
  if (failure.kind === "unauthenticated")
    return "Your session has expired. Sign in again.";
  if (failure.kind === "forbidden") return "This account cannot read it.";
  return "Try again in a moment.";
}

export async function loadAdminUsersWith(
  identity: Pick<IdentityApi, "listUsers" | "listEnterprises">,
): Promise<Loaded<AdminUsersData>> {
  // No enterprise argument reads every enterprise's users and the platform admins.
  const [users, enterprises] = await Promise.all([
    identity.listUsers(),
    identity.listEnterprises(),
  ]);
  if (!users.ok)
    return {
      status: "unavailable",
      message: `Users could not be read. ${failureAdvice(users)}`,
    };
  return {
    status: "ok",
    data: {
      users: users.data.users,
      enterprises: enterprises.ok
        ? enterprises.data.enterprises.map((enterprise) => ({
            enterpriseId: enterprise.enterprise_id,
            name: enterprise.name,
          }))
        : null,
      namesMessage: enterprises.ok
        ? null
        : `Enterprise names could not be read. ${failureAdvice(enterprises)}`,
    },
  };
}
