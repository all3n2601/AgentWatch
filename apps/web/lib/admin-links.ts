// Invite and password-reset links. The origin is never taken from anything the client sends:
// it is the operator's configured public URL, or in development and off mode the request's
// own Host. A link carries its one-time token only in the query string of the sign-in pages
// (next.config.ts sends those pages with no Referer and no caching).

/** The server setting that holds the canonical origin of this site. */
export const PUBLIC_URL_VARIABLE = "AGENTWATCH_WEB_PUBLIC_URL";
/** How long the worker keeps an invite or reset token valid; shown beside every link. */
export const LINK_VALID_DAYS = 7;

const INVITE_PATH = "/accept-invite";
const RESET_PATH = "/reset-password";
const ORIGIN_HINT = "an origin such as https://agentwatch.example.com";
// A hostname or IPv4 address, or a bracketed IPv6 address, with an optional port.
const HOST_HEADER =
  /^(?:[a-z0-9]([a-z0-9.-]*[a-z0-9])?|\[[0-9a-f:.]+\])(?::\d{1,5})?$/i;

/** `base` reduced to its origin; throws for anything that is not an http(s) URL. */
function originOf(base: string): string {
  const url = new URL(base);
  if (url.protocol !== "https:" && url.protocol !== "http:")
    throw new TypeError("A link origin must be an http or https URL.");
  return url.origin;
}

function link(base: string, path: string, token: string): string {
  return `${originOf(base)}${path}?token=${encodeURIComponent(token)}`;
}

/** `<origin>/accept-invite?token=<encoded>`. */
export const inviteUrl = (base: string, token: string) =>
  link(base, INVITE_PATH, token);

/** `<origin>/reset-password?token=<encoded>`. */
export const resetUrl = (base: string, token: string) =>
  link(base, RESET_PATH, token);

export type LinkOrigin =
  { ok: true; origin: string } | { ok: false; message: string };

function parseConfigured(value: string): LinkOrigin {
  const invalid: LinkOrigin = {
    ok: false,
    message: `${PUBLIC_URL_VARIABLE} must be ${ORIGIN_HINT}, with no path, credentials, query or fragment. No link was created.`,
  };
  let url: URL;
  try {
    url = new URL(value);
  } catch {
    return invalid;
  }
  const plain =
    (url.protocol === "https:" || url.protocol === "http:") &&
    !url.username &&
    !url.password &&
    url.pathname === "/" &&
    !url.search &&
    !url.hash;
  return plain ? { ok: true, origin: url.origin } : invalid;
}

/**
 * The origin invite and reset links are built on. `configured` is `AGENTWATCH_WEB_PUBLIC_URL`
 * and always wins. Without it, only development and off mode (`allowRequestOrigin`) may use
 * the request's `Host`, checked for shape, with `X-Forwarded-Proto` limited to http or https;
 * production fails closed because a Host header can be forged by the sender.
 */
export function resolveLinkOrigin({
  configured,
  allowRequestOrigin,
  host,
  forwardedProto,
}: {
  configured: string | undefined;
  allowRequestOrigin: boolean;
  host: string | null;
  forwardedProto: string | null;
}): LinkOrigin {
  const value = configured?.trim();
  if (value) return parseConfigured(value);
  if (!allowRequestOrigin)
    return {
      ok: false,
      message: `Set ${PUBLIC_URL_VARIABLE} on the web server to this site's public origin (${ORIGIN_HINT}) so invite and reset links point at the right place. Nothing was created.`,
    };
  const candidate = host?.trim() ?? "";
  if (!HOST_HEADER.test(candidate))
    return {
      ok: false,
      message: `The request has no usable Host header. Set ${PUBLIC_URL_VARIABLE} on the web server. Nothing was created.`,
    };
  const protocol =
    forwardedProto?.split(",")[0]?.trim().toLowerCase() === "https"
      ? "https"
      : "http";
  return { ok: true, origin: new URL(`${protocol}://${candidate}`).origin };
}
