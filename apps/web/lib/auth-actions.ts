"use server";

import type { Route } from "next";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { createAuthActions, type AuthFormState } from "./auth-actions-core";
import { serverIdentityApi } from "./identity-server";

// Server Actions for the sign-in pages. Next checks the Origin of each call, so no separate
// CSRF token is needed. The bodies are thin on purpose: the logic is in auth-actions-core.ts.

async function actions() {
  const store = await cookies();
  return createAuthActions({
    identity: serverIdentityApi(),
    cookies: {
      get: (name) => store.get(name)?.value,
      set: (name, value, options) => store.set(name, value, options),
      delete: (name) => store.delete({ name, path: "/" }),
    },
    // The locations are computed from the worker's role and a validated `next` path, so
    // they cannot be typed routes (see lib/routes.ts).
    redirect: (location) => redirect(location as Route),
  });
}

export async function loginAction(
  previous: AuthFormState,
  form: FormData,
): Promise<AuthFormState> {
  return (await actions()).login(previous, form);
}

export async function acceptInviteAction(
  previous: AuthFormState,
  form: FormData,
): Promise<AuthFormState> {
  return (await actions()).acceptInvite(previous, form);
}

export async function resetPasswordAction(
  previous: AuthFormState,
  form: FormData,
): Promise<AuthFormState> {
  return (await actions()).resetPassword(previous, form);
}

export async function logoutAction(): Promise<void> {
  await (await actions()).logout();
}
