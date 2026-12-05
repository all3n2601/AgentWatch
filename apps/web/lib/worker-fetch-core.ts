import type { WebAuthMode } from "./web-auth";

// The credential logic behind `workerFetch` (worker-fetch.ts), split out so tests can supply
// the cookie, mode and transport without a Next.js request.

/** The worker's base URL for server-side calls. */
export function apiUrl() {
  return process.env.AGENTWATCH_API_URL || "http://127.0.0.1:8090";
}

/**
 * A function that logs, once, that `AGENTWATCH_API_URL` holds a username or password. Such a
 * URL never matches `isUnderBaseUrl`, so the session would silently go unsent. The URL itself
 * is not printed, since it carries the secret.
 */
export function createApiUrlWarning(
  log: (message: string) => void = (message) => console.error(message),
): (baseUrl: string) => void {
  let warned = false;
  return (baseUrl) => {
    if (warned) return;
    let url: URL;
    try {
      url = new URL(baseUrl);
    } catch {
      return;
    }
    if (!url.username && !url.password) return;
    warned = true;
    log(
      "AGENTWATCH_API_URL contains a username or password. The web server refuses to send session credentials to such a URL and sign-in will fail until it is removed. Use a plain origin such as http://worker:8090.",
    );
  };
}
/** The process-wide warning shared by worker calls and sign-in. */
export const warnApiUrlUserinfo = createApiUrlWarning();

/** Same call shape as `fetch`, so it can be injected wherever a `fetch` is accepted. */
export type WorkerFetch = typeof fetch;

export type WorkerFetchDeps = {
  /** The worker's base URL (`apiUrl()`); credentials go only to URLs under it. */
  baseUrl: () => string;
  mode: () => WebAuthMode;
  /** The service token used in `off` mode outside production; unset sends no credential. */
  serviceToken: () => string | undefined;
  /** `NODE_ENV`; the service token is never attached when it is "production". */
  nodeEnv: () => string | undefined;
  /** Called whenever an `off`-mode call is about to be credentialed; logs once. */
  warnOffMode: () => void;
  /** Called with the base URL on every call; reports a base URL that holds userinfo once. */
  warnApiUrl?: (baseUrl: string) => void;
  /** The signed-in session's token from the request cookie, or null. */
  sessionToken: () => Promise<string | null>;
  fetchImpl?: typeof fetch;
};

/** Whether `target` is the worker's origin and inside its base path (not merely a string prefix). */
export function isUnderBaseUrl(target: string | URL, base: string): boolean {
  let url: URL;
  let root: URL;
  try {
    url = new URL(target);
    root = new URL(base);
  } catch {
    return false;
  }
  if (url.origin !== root.origin || url.username || url.password) return false;
  const prefix = root.pathname.replace(/\/+$/, "");
  return (
    prefix === "" ||
    url.pathname === prefix ||
    url.pathname.startsWith(`${prefix}/`)
  );
}

export function createWorkerFetch({
  baseUrl,
  mode,
  serviceToken,
  nodeEnv,
  warnOffMode,
  warnApiUrl = () => {},
  sessionToken,
  fetchImpl = fetch,
}: WorkerFetchDeps): WorkerFetch {
  return async (input, init) => {
    warnApiUrl(baseUrl());
    const target = input instanceof Request ? input.url : input;
    if (!isUnderBaseUrl(target, baseUrl())) return fetchImpl(input, init);
    const headers = new Headers(
      init?.headers ?? (input instanceof Request ? input.headers : undefined),
    );
    if (!headers.has("authorization")) {
      let token: string | null | undefined;
      if (mode() === "off") {
        warnOffMode();
        // Production ignores the service token: `off` there is a misconfiguration, and
        // honouring it would make every anonymous visitor the platform service.
        token = nodeEnv() === "production" ? undefined : serviceToken();
      } else token = await sessionToken();
      if (token) headers.set("authorization", `Bearer ${token}`);
    }
    // The worker's routes do not redirect. A redirect is returned as is rather than followed,
    // so the Authorization header is never replayed to the redirect target.
    return fetchImpl(input, { ...init, headers, redirect: "manual" });
  };
}
