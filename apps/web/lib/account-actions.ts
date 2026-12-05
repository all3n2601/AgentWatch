"use server";

import {
  createAccountActions,
  type ChangePasswordState,
} from "./account-actions-core";
import { sessionIdentityApi } from "./identity-server";
import { requireSession } from "./session";

// Server Actions for the signed-in user's own account. Next checks the Origin of each call; each
// action also re-checks the session itself (a page guard does not protect an action). The
// worker identifies the user from the session cookie, so no user id crosses from the browser.
// The logic is in account-actions-core.ts.

export async function changePasswordAction(
  previous: ChangePasswordState,
  form: FormData,
): Promise<ChangePasswordState> {
  return createAccountActions({
    identity: sessionIdentityApi(),
    requireSession: () => requireSession("/settings"),
  }).changePassword(previous, form);
}
