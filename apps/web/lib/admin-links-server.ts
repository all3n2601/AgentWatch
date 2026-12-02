import "server-only";
import { headers } from "next/headers";
import {
  PUBLIC_URL_VARIABLE,
  resolveLinkOrigin,
  type LinkOrigin,
} from "./admin-links";
import { webAuthMode } from "./web-auth";

/**
 * The origin for invite and reset links in this request. `AGENTWATCH_WEB_PUBLIC_URL` is the
 * canonical value; only development builds and `AGENTWATCH_WEB_AUTH=off` may fall back to
 * the request's own Host (lib/admin-links.ts). Production without the setting fails closed.
 */
export async function requestLinkOrigin(): Promise<LinkOrigin> {
  const requestHeaders = await headers();
  return resolveLinkOrigin({
    configured: process.env[PUBLIC_URL_VARIABLE],
    allowRequestOrigin:
      process.env.NODE_ENV !== "production" || webAuthMode() === "off",
    host: requestHeaders.get("host"),
    forwardedProto: requestHeaders.get("x-forwarded-proto"),
  });
}
