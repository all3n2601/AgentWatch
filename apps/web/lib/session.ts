import "server-only";
import type { Route } from "next";
import { cookies } from "next/headers";
import { notFound, redirect } from "next/navigation";
import { cache } from "react";
import { serverIdentityApi } from "./identity-server";
import { createGuards, resolveSession } from "./session-core";
import { SESSION_COOKIE, warnWebAuthOff, webAuthMode } from "./web-auth";

export {
  AccountSuspendedError,
  LOCAL_DEV_SESSION,
  WorkerUnavailableError,
  type Session,
} from "./session-core";

/**
 * The signed-in session for this request, or null. `cache` makes it one `me` call per
 * request however many components ask. Throws `WorkerUnavailableError` when the worker
 * cannot say who is signed in, so an outage is not shown as a sign-out.
 */
export const getSession = cache(() =>
  resolveSession({
    mode: webAuthMode(),
    warnOffMode: warnWebAuthOff,
    readToken: async () => (await cookies()).get(SESSION_COOKIE)?.value || null,
    // Plain fetch: the token is passed explicitly, so no second cookie read is needed.
    me: (token) => serverIdentityApi().me(token),
  }),
);

/** The only guards pages and server actions call to gate access. */
export const {
  requireSession,
  requireAdmin,
  requireIdentityAdmin,
  requireMember,
} = createGuards({
  getSession,
  authMode: webAuthMode,
  // Guards redirect to computed paths (`/login?next=...`); `Route` is the documented cast
  // for those (see lib/routes.ts).
  redirect: (url) => redirect(url as Route),
  notFound,
});
