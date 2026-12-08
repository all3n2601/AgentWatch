import { safeNextPath, type WebAuthMode } from "./web-auth";

// The decisions `proxy.ts` makes, with the request reduced to plain values so tests can drive
// them. The proxy only checks that a session cookie exists; it asks the worker nothing and
// grants nothing. Pages re-check with `requireSession()`.

/** The landing page. A visitor with no session who asks for `/` is served this page in its place. */
export const LANDING_PATH = "/welcome";

/** Pages that must work without a session: the landing page, sign-in and the two token-link pages. */
export const PUBLIC_PATHS = [
  LANDING_PATH,
  "/login",
  "/accept-invite",
  "/reset-password",
];

/** `?reason=` values the login page understands. */
export const SESSION_REASON = { suspended: "suspended" } as const;

/** The request header that carries the visited path to server components (always set here). */
export const NEXT_PATH_HEADER = "x-aw-next-path";

export type ProxyDecision =
  | { kind: "next"; nextPath: string; clearSessionCookie: boolean }
  | { kind: "redirect"; location: string }
  | { kind: "rewrite"; location: string; nextPath: string }
  | { kind: "unauthorized" };

export function decideProxy({
  mode,
  hasSessionCookie,
  pathname,
  search,
}: {
  mode: WebAuthMode;
  hasSessionCookie: boolean;
  pathname: string;
  search: string;
}): ProxyDecision {
  const visited = `${pathname}${search}`;
  const nextPath = safeNextPath(visited);
  const isPublic = PUBLIC_PATHS.includes(pathname);
  // The address stays `/`: a visitor who is not signed in sees the landing page there, and the
  // browser keeps the root address to sign in from.
  if (mode === "required" && !hasSessionCookie && pathname === "/")
    return { kind: "rewrite", location: LANDING_PATH, nextPath };
  if (mode === "required" && !hasSessionCookie && !isPublic) {
    // A fetch from the page cannot follow a redirect to HTML meaningfully.
    if (pathname.startsWith("/api/")) return { kind: "unauthorized" };
    return {
      kind: "redirect",
      location:
        nextPath === "/"
          ? "/login"
          : `/login?next=${encodeURIComponent(nextPath)}`,
    };
  }
  // The login page explains a suspended account; the cookie that got it there is dead weight.
  const clearSessionCookie =
    hasSessionCookie &&
    pathname === "/login" &&
    new URLSearchParams(search).get("reason") === SESSION_REASON.suspended;
  return { kind: "next", nextPath, clearSessionCookie };
}
