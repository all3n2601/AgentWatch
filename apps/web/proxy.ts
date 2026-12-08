import { NextResponse, type NextRequest } from "next/server";
import { decideProxy, NEXT_PATH_HEADER } from "./lib/proxy-core";
import { SESSION_COOKIE, webAuthMode } from "./lib/web-auth";

/**
 * Sends a visitor with no session cookie to the login page. It checks that the cookie
 * exists, nothing more: pages and server actions verify the session with the worker.
 */
export function proxy(request: NextRequest) {
  const { pathname, search } = request.nextUrl;
  const decision = decideProxy({
    mode: webAuthMode(),
    hasSessionCookie: request.cookies.has(SESSION_COOKIE),
    pathname,
    search,
  });
  if (decision.kind === "unauthorized")
    return NextResponse.json(
      { detail: "Sign in to use this API." },
      { status: 401 },
    );
  if (decision.kind === "redirect")
    return NextResponse.redirect(new URL(decision.location, request.url));
  // Overwrites any value the client sent, so the header can be trusted as the proxy's own.
  const headers = new Headers(request.headers);
  headers.set(NEXT_PATH_HEADER, decision.nextPath);
  if (decision.kind === "rewrite")
    return NextResponse.rewrite(new URL(decision.location, request.url), {
      request: { headers },
    });
  const response = NextResponse.next({ request: { headers } });
  if (decision.clearSessionCookie)
    response.cookies.set(SESSION_COOKIE, "", { path: "/", maxAge: 0 });
  return response;
}

// Every path except Next's internal assets, the favicon and static files under `public/`.
// Next reads this at build time, so it must be a literal; tests/proxy.test.ts checks it.
export const config = {
  matcher: [
    "/((?!_next/static|_next/image|favicon\\.ico|scenes/|.*\\.(?:svg|png|jpg|jpeg|gif|webp|ico|glb)$).*)",
  ],
};
