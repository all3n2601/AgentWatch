import "server-only";
import { createRouteGuard } from "./route-guard-core";
import { getSession } from "./session";

export type { RouteAccess } from "./route-guard-core";

/** Wraps every API route handler: `export const GET = guardedRoute("session", async (request, context, session) => ...)`. */
export const guardedRoute = createRouteGuard({ getSession });
