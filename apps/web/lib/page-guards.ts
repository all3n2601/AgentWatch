import "server-only";
import { headers } from "next/headers";
import { NEXT_PATH_HEADER } from "./proxy-core";
import {
  requireAdmin,
  requireIdentityAdmin,
  requireSession,
  type Session,
} from "./session";

// Page-level guards. Next.js does not re-run layouts on client-side navigation, so every page
// checks the session itself rather than relying on the workspace layout. The proxy records
// the visited path in a request header so a sign-in redirect can return to it.

async function visitedPath(): Promise<string | undefined> {
  return (await headers()).get(NEXT_PATH_HEADER) ?? undefined;
}

/** The signed-in session, or a redirect to sign in. Call first in every member-visible page. */
export async function requirePageSession(): Promise<Session> {
  return requireSession(await visitedPath());
}

/** A platform admin session; a member gets the not-found page. */
export async function requirePageAdmin(): Promise<Session> {
  return requireAdmin(await visitedPath());
}

/**
 * A platform admin session for the admin area, which reads the worker's identity routes. A member
 * gets the not-found page, and so does everyone when web auth is `off`: that mode has no account,
 * so the worker would refuse every call these pages make.
 */
export async function requirePageIdentityAdmin(): Promise<Session> {
  return requireIdentityAdmin(await visitedPath());
}
