import type { WebAuthMode } from "./web-auth";

// The credential logic behind `workerFetch` (worker-fetch.ts), split out so tests can supply
// the cookie, mode and transport without a Next.js request.

/** The worker's base URL for server-side calls. */
export function apiUrl() {
  return process.env.AGENTWATCH_API_URL || "http://127.0.0.1:8090";
}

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
  sessionToken,
  fetchImpl = fetch,
}: WorkerFetchDeps): WorkerFetch {
  return async (input, init) => {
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
