import { parseEnterpriseScope, UNASSIGNED_SCOPE } from "./enterprise-scope";
import type { Role } from "./identity-api";

// Which Home a signed-in viewer sees. The role comes from the verified server session, never
// from the request. Pure, so the routing decision is tested without rendering.

export type HomeAudience =
  /** The enterprise's own recorded live runs; `enterprise` is an admin's validated scope. */
  | { kind: "live"; enterprise: string | undefined }
  /** The project's research dataset, for a platform admin who has chosen no enterprise. */
  | { kind: "dataset" };

type Raw = string | readonly string[] | undefined;

/**
 * A member always gets the live Home, pinned to their own enterprise: any `?enterprise=` they
 * send is ignored (the worker pins them too). A platform admin gets it only with a usable
 * scope (an enterprise UUID or `unassigned`); anything else keeps the dataset Home.
 */
export function homeAudience(role: Role, rawEnterprise: Raw): HomeAudience {
  if (role !== "platform_admin") return { kind: "live", enterprise: undefined };
  const enterprise = parseEnterpriseScope(rawEnterprise);
  return enterprise === undefined
    ? { kind: "dataset" }
    : { kind: "live", enterprise };
}

/** The model switcher's query parameters, read only when each is one plain value. */
export function liveHomeQuery(params: { model?: Raw; unlabelled?: Raw }): {
  model: string | undefined;
  unlabelled: boolean;
} {
  return {
    model: typeof params.model === "string" ? params.model : undefined,
    unlabelled: params.unlabelled === "1",
  };
}

/**
 * Whose runs the live Home names: the member's enterprise, or an admin's chosen scope (the
 * enterprise's name when the list was readable, else its id).
 */
export function liveScopeName({
  enterprise,
  memberEnterpriseName,
  choices,
}: {
  enterprise: string | undefined;
  memberEnterpriseName: string | undefined;
  choices: readonly { enterprise_id: string; name: string }[] | null;
}): string {
  if (enterprise === undefined)
    return memberEnterpriseName ?? "Your enterprise";
  if (enterprise === UNASSIGNED_SCOPE) return "Unassigned runs";
  const match = choices?.find((choice) => choice.enterprise_id === enterprise);
  return match ? match.name : `Enterprise ${enterprise}`;
}
