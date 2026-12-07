"use server";

import { refresh } from "next/cache";
import {
  createAdminActions,
  type AdminResult,
  type NewEnterpriseResult,
  type EnterpriseStatus,
  type InviteState,
  type LinkResult,
  type UserStatus,
} from "./admin-actions-core";
import { requestLinkOrigin } from "./admin-links-server";
import { sessionIdentityApi } from "./identity-server";
import { ADMIN_PATHS } from "./routes";
import { requireSession } from "./session";

// Server Actions for the platform admin dashboard. Next checks the Origin of each call; each
// action also re-checks that the session is a platform admin itself (a page guard does not
// protect an action) before any worker call. The logic is in admin-actions-core.ts.

function actions() {
  return createAdminActions({
    identity: sessionIdentityApi(),
    requireSession: () => requireSession(ADMIN_PATHS.admin),
    refresh,
    linkOrigin: requestLinkOrigin,
  });
}

export async function createEnterpriseWithProfileAction(input: {
  name: string;
  slug: string;
  profile: unknown;
  invitees: readonly string[];
}): Promise<NewEnterpriseResult> {
  return actions().createEnterpriseWithProfile(input);
}

export async function saveEnterpriseProfileAction(
  enterpriseId: string,
  profile: unknown,
  expectedUpdatedAt: string | null,
): Promise<AdminResult> {
  return actions().saveEnterpriseProfile(
    enterpriseId,
    profile,
    expectedUpdatedAt,
  );
}

export async function setEnterpriseStatusAction(
  enterpriseId: string,
  status: EnterpriseStatus,
): Promise<AdminResult> {
  return actions().setEnterpriseStatus(enterpriseId, status);
}

export async function setUserStatusAction(
  userId: string,
  status: UserStatus,
  revokeKeys = false,
): Promise<AdminResult> {
  return actions().setUserStatus(userId, status, revokeKeys);
}

export async function revokeUserSessionsAction(
  userId: string,
): Promise<AdminResult> {
  return actions().revokeUserSessions(userId);
}

export async function revokeKeyAsAdminAction(
  keyId: string,
): Promise<AdminResult> {
  return actions().revokeKey(keyId);
}

export async function createPasswordResetAction(
  userId: string,
): Promise<LinkResult> {
  return actions().createPasswordReset(userId);
}

export async function createInviteAction(
  enterpriseId: string,
  previous: InviteState,
  form: FormData,
): Promise<InviteState> {
  return actions().createInvite(enterpriseId, previous, form);
}
