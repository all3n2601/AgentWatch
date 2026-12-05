import "server-only";
import { createIdentityApi } from "./identity-api";
import { workerFetch } from "./worker-fetch";
import { apiUrl, warnApiUrlUserinfo } from "./worker-fetch-core";

/**
 * The identity API client for sign-in, sign-out and session lookups. It uses plain `fetch`
 * and passes tokens explicitly, so it never reads the request cookie itself.
 */
export function serverIdentityApi() {
  const base = apiUrl();
  warnApiUrlUserinfo(base);
  return createIdentityApi(base);
}

/**
 * The identity API client for calls made as the signed-in user: `workerFetch` attaches the
 * session from the request cookie as the bearer. Must run inside a request.
 */
export function sessionIdentityApi() {
  return createIdentityApi(apiUrl(), workerFetch);
}
