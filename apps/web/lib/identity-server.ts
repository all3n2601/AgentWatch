import "server-only";
import { createIdentityApi } from "./identity-api";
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
