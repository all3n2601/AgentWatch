import type { Session } from "./session-core";

/** What the account menu shows about the signed-in user; plain strings, safe for a client prop. */
export type AccountSummary = {
  email: string;
  /** The enterprise's name, or a label for accounts that belong to none. */
  scope: string;
  roleLabel: string;
  /** False when web auth is off: there is no session to end. */
  canSignOut: boolean;
};

export function summarizeAccount(
  session: Session,
  { canSignOut }: { canSignOut: boolean },
): AccountSummary {
  const isAdmin = session.user.role === "platform_admin";
  return {
    email: session.user.email,
    scope:
      session.enterprise?.name ??
      (isAdmin ? "All enterprises" : "No enterprise"),
    roleLabel: isAdmin ? "Platform admin" : "Member",
    canSignOut,
  };
}
