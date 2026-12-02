import "server-only";
import { cookies } from "next/headers";
import { serviceToken, SESSION_COOKIE, webAuthMode } from "./web-auth";
import { apiUrl, createWorkerFetch } from "./worker-fetch-core";

/**
 * `fetch` for calls from the web server to the worker. It attaches the signed-in user's
 * session token (read from the request cookie) as a bearer, but only to URLs under
 * `apiUrl()`, and never replaces an `Authorization` header the caller set. With
 * `AGENTWATCH_WEB_AUTH=off` it presents `AGENTWATCH_SERVICE_TOKEN` instead, when one is set.
 * Must run inside a request, as it reads cookies.
 */
export const workerFetch = createWorkerFetch({
  baseUrl: apiUrl,
  mode: () => webAuthMode(),
  serviceToken: () => serviceToken(),
  sessionToken: async () =>
    (await cookies()).get(SESSION_COOKIE)?.value || null,
});
