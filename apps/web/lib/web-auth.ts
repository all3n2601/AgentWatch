// Settings shared by the web server's sign-in code. Nothing here reads a request, so it is
// safe to import from tests and from route handlers alike.

/** The browser cookie that holds the worker's session token (HttpOnly; never in a URL). */
export const SESSION_COOKIE = "aw_session";

/**
 * `required` (the default) makes every page and worker call need a signed-in session.
 * `off` is for local development only: pages treat the visitor as a platform admin and
 * worker calls carry `AGENTWATCH_SERVICE_TOKEN` when one is set.
 */
export type WebAuthMode = "required" | "off";

/**
 * An unset or empty value is `required`. A value that is neither mode throws, so a typo such
 * as `OFF` or `disabled` can never silently open or silently close the app.
 */
export function webAuthMode(
  env: Record<string, string | undefined> = process.env,
): WebAuthMode {
  const value = env.AGENTWATCH_WEB_AUTH?.trim();
  if (!value || value === "required") return "required";
  if (value === "off") return "off";
  throw new Error(
    `AGENTWATCH_WEB_AUTH must be "required" or "off" (lowercase); got "${value}".`,
  );
}

/**
 * A function that logs, the first time it is called, that web auth is off. In production the
 * message also says the service token is ignored (see `createWorkerFetch`). Logger and
 * environment are injected so tests do not touch globals.
 */
export function createOffModeWarning(
  log: (message: string) => void = (message) => console.warn(message),
  nodeEnv: () => string | undefined = () => process.env.NODE_ENV,
): () => void {
  let warned = false;
  return () => {
    if (warned) return;
    warned = true;
    log(
      nodeEnv() === "production"
        ? "AGENTWATCH_WEB_AUTH=off is for local development only. This is a production build, so AGENTWATCH_SERVICE_TOKEN is ignored and worker calls carry no credential; every visitor still acts as a platform admin in the UI. Remove AGENTWATCH_WEB_AUTH=off from this deployment."
        : "AGENTWATCH_WEB_AUTH=off: every visitor acts as a platform admin and worker calls use AGENTWATCH_SERVICE_TOKEN. This is for local development only; never use it on a shared or deployed host.",
    );
  };
}
/** The process-wide warning, shared by worker calls and session lookups. */
export const warnWebAuthOff = createOffModeWarning();

/**
 * The optional bearer the web server presents to the worker when web auth is off. It is never
 * presented from a production build (`createWorkerFetch`), so a shared root `.env` that holds
 * the deployment's service secret cannot turn an `off` setting into an open proxy.
 */
export const serviceToken = (
  env: Record<string, string | undefined> = process.env,
) => env.AGENTWATCH_SERVICE_TOKEN || undefined;

const MAX_NEXT_PATH_LENGTH = 2048;
// Browsers drop tabs and newlines inside a URL, so "/\t/evil.test" would become "//evil.test".
const CONTROL_CHARACTER = /[\u0000-\u001f\u007f]/;

/**
 * The post-login destination, or `/` when `raw` is anything but a same-site absolute path.
 * A single leading slash, no backslash (some browsers read it as a slash) and no control
 * characters keep a crafted `?next=` from sending the user to another site.
 */
export function safeNextPath(raw: string | null | undefined): string {
  if (
    typeof raw !== "string" ||
    raw.length > MAX_NEXT_PATH_LENGTH ||
    !raw.startsWith("/") ||
    raw.startsWith("//") ||
    raw.includes("\\") ||
    CONTROL_CHARACTER.test(raw)
  )
    return "/";
  return raw;
}

/** Attributes of the session cookie; its lifetime ends when the worker's session does. */
export function sessionCookieOptions(
  expiresAt: Date,
  {
    now = new Date(),
    nodeEnv = process.env.NODE_ENV,
  }: { now?: Date; nodeEnv?: string } = {},
) {
  return {
    httpOnly: true,
    sameSite: "lax" as const,
    secure: nodeEnv === "production",
    path: "/",
    maxAge: Math.max(
      0,
      Math.floor((expiresAt.getTime() - now.getTime()) / 1000),
    ),
  };
}
