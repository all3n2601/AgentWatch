"use server";

import { refresh } from "next/cache";
import { sessionIdentityApi } from "./identity-server";
import {
  createKeyActions,
  type CreateKeyState,
  type RevokeKeyResult,
} from "./key-actions-core";
import { requireSession } from "./session";

// Server Actions for the Settings SDK key manager. Next checks the Origin of each call; each
// action also re-checks the session itself (a page guard does not protect an action). The
// logic is in key-actions-core.ts.

function actions() {
  return createKeyActions({
    identity: sessionIdentityApi(),
    requireSession: () => requireSession("/settings"),
    refresh,
  });
}

export async function createKeyAction(
  previous: CreateKeyState,
  form: FormData,
): Promise<CreateKeyState> {
  return actions().create(previous, form);
}

export async function revokeKeyAction(keyId: string): Promise<RevokeKeyResult> {
  return actions().revoke(keyId);
}
