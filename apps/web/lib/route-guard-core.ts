import {
  AccountSuspendedError,
  WorkerUnavailableError,
  type Session,
} from "./session-core";

// The session check every API route handler runs, with the session lookup passed in so tests
// can drive it. The proxy only checks that a cookie exists; a junk cookie must still be
// refused here, so no route reads anything before this has run.

/** `session`: any signed-in user. `admin`: platform admins only. */
export type RouteAccess = "session" | "admin";

const NO_STORE = { "Cache-Control": "no-store" };
const refuse = (status: number, kind: string, error: string) =>
  Response.json({ error, kind }, { status, headers: NO_STORE });

export function createRouteGuard({
  getSession,
}: {
  getSession: () => Promise<Session | null>;
}) {
  /**
   * Wraps a handler so it runs only for an allowed session and receives that session. The
   * route's own second argument (its params) is passed through unchanged.
   */
  return function guardedRoute<Context>(
    access: RouteAccess,
    handler: (
      request: Request,
      context: Context,
      session: Session,
    ) => Response | Promise<Response>,
  ) {
    return async (request: Request, context: Context): Promise<Response> => {
      let session: Session | null;
      try {
        session = await getSession();
      } catch (error) {
        if (error instanceof AccountSuspendedError)
          return refuse(
            403,
            "suspended",
            "This account or its enterprise is suspended.",
          );
        if (error instanceof WorkerUnavailableError)
          return refuse(
            503,
            "unavailable",
            "The sign-in service is unavailable. Try again shortly.",
          );
        throw error;
      }
      if (!session)
        return refuse(401, "unauthenticated", "Sign in to continue.");
      if (access === "admin" && session.user.role !== "platform_admin")
        return refuse(403, "forbidden", "This account cannot use that.");
      return handler(request, context, session);
    };
  };
}
