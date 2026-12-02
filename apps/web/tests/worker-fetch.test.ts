import assert from "node:assert/strict";
import test from "node:test";
import {
  createApiUrlWarning,
  createWorkerFetch,
} from "../lib/worker-fetch-core";
import { createOffModeWarning, type WebAuthMode } from "../lib/web-auth";

const BASE = "http://127.0.0.1:8090";

function harness({
  mode = "required",
  cookie = "cookie-token",
  serviceToken,
  base = BASE,
  nodeEnv = "development",
}: {
  mode?: WebAuthMode;
  cookie?: string | null;
  serviceToken?: string;
  base?: string;
  nodeEnv?: string;
} = {}) {
  const calls: { url: string; init: RequestInit | undefined }[] = [];
  let cookieReads = 0;
  const warnings: string[] = [];
  const warnOffMode = createOffModeWarning(
    (message) => warnings.push(message),
    () => nodeEnv,
  );
  const workerFetch = createWorkerFetch({
    baseUrl: () => base,
    mode: () => mode,
    serviceToken: () => serviceToken,
    nodeEnv: () => nodeEnv,
    warnOffMode,
    sessionToken: async () => {
      cookieReads += 1;
      return cookie;
    },
    fetchImpl: async (input, init) => {
      calls.push({ url: String(input), init });
      return new Response("{}");
    },
  });
  const authorization = (index = 0) =>
    new Headers(calls[index]?.init?.headers).get("authorization");
  return {
    workerFetch,
    calls,
    authorization,
    warnings,
    cookieReads: () => cookieReads,
  };
}

test("the session cookie token is attached to worker URLs", async () => {
  const { workerFetch, authorization, calls } = harness();
  await workerFetch(`${BASE}/v1/runs?limit=1`, { cache: "no-store" });
  assert.equal(authorization(), "Bearer cookie-token");
  assert.equal(calls[0]?.init?.cache, "no-store");
});

test("a URL object under the worker URL gets the token too", async () => {
  const { workerFetch, authorization } = harness();
  await workerFetch(new URL(`${BASE}/v1/runs`));
  assert.equal(authorization(), "Bearer cookie-token");
});

test("no credential goes to another origin, host prefix or userinfo trick", async () => {
  const { workerFetch, calls, cookieReads } = harness({
    mode: "off",
    serviceToken: "service-secret-token",
  });
  for (const url of [
    "https://other.test/v1/runs",
    "http://127.0.0.1:8090.evil.test/v1/runs",
    "http://127.0.0.1:8090@evil.test/v1/runs",
    "http://127.0.0.1:8091/v1/runs",
    "/relative/path",
    "not a url",
  ])
    await workerFetch(url);
  for (const call of calls)
    assert.equal(new Headers(call.init?.headers).get("authorization"), null);
  assert.equal(calls.length, 6);
  assert.equal(cookieReads(), 0);
});

test("a base URL with a path only credentials that path", async () => {
  const { workerFetch, calls } = harness({ base: "http://gateway.test/aw/" });
  await workerFetch("http://gateway.test/aw/v1/runs");
  await workerFetch("http://gateway.test/other/v1/runs");
  await workerFetch("http://gateway.test/awful");
  const sent = calls.map((call) =>
    new Headers(call.init?.headers).get("authorization"),
  );
  assert.deepEqual(sent, ["Bearer cookie-token", null, null]);
});

test("an explicit Authorization header is never overridden", async () => {
  const { workerFetch, authorization } = harness();
  await workerFetch(`${BASE}/v1/auth/me`, {
    headers: { Authorization: "Bearer explicit" },
  });
  assert.equal(authorization(), "Bearer explicit");
});

test("other headers are preserved when the token is attached", async () => {
  const { workerFetch, calls } = harness();
  await workerFetch(`${BASE}/v1/x`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
  });
  const headers = new Headers(calls[0]?.init?.headers);
  assert.equal(headers.get("content-type"), "application/json");
  assert.equal(calls[0]?.init?.method, "POST");
});

test("without a session cookie no Authorization header is sent", async () => {
  const { workerFetch, authorization } = harness({ cookie: null });
  await workerFetch(`${BASE}/v1/runs`);
  assert.equal(authorization(), null);
});

test("the service token is attached only in off mode and ignores the cookie there", async () => {
  const off = harness({
    mode: "off",
    serviceToken: "service-secret-token",
  });
  await off.workerFetch(`${BASE}/v1/runs`);
  assert.equal(off.authorization(), "Bearer service-secret-token");
  assert.equal(off.cookieReads(), 0);

  const required = harness({ serviceToken: "service-secret-token" });
  await required.workerFetch(`${BASE}/v1/runs`);
  assert.equal(required.authorization(), "Bearer cookie-token");
});

test("off mode without a service token sends no Authorization header", async () => {
  const { workerFetch, authorization } = harness({ mode: "off" });
  await workerFetch(`${BASE}/v1/runs`);
  assert.equal(authorization(), null);
});

test("a Request input keeps its own headers and gets the token", async () => {
  const { workerFetch, calls } = harness();
  await workerFetch(
    new Request(`${BASE}/v1/runs`, { headers: { "X-Trace": "abc" } }),
  );
  const headers = new Headers(calls[0]?.init?.headers);
  assert.equal(headers.get("x-trace"), "abc");
  assert.equal(headers.get("authorization"), "Bearer cookie-token");

  const explicit = harness();
  await explicit.workerFetch(
    new Request(`${BASE}/v1/runs`, {
      headers: { Authorization: "Bearer from-request" },
    }),
  );
  assert.equal(explicit.authorization(), "Bearer from-request");

  const foreign = harness();
  await foreign.workerFetch(new Request("https://other.test/x"));
  assert.equal(foreign.authorization(), null);
});

test("credentialed calls never follow redirects, so the token is not replayed", async () => {
  const { workerFetch, calls } = harness();
  await workerFetch(`${BASE}/v1/runs`, { redirect: "follow" });
  assert.equal(calls[0]?.init?.redirect, "manual");
});

test("a 3xx answer from the worker is returned as is", async () => {
  const workerFetch = createWorkerFetch({
    baseUrl: () => BASE,
    mode: () => "required",
    serviceToken: () => undefined,
    nodeEnv: () => "development",
    warnOffMode: () => {},
    sessionToken: async () => "cookie-token",
    fetchImpl: async () =>
      new Response(null, {
        status: 307,
        headers: { Location: "https://x.test/" },
      }),
  });
  const response = await workerFetch(`${BASE}/v1/runs/`);
  assert.equal(response.status, 307);
});

test("production never attaches the service token in off mode", async () => {
  const { workerFetch, authorization, cookieReads } = harness({
    mode: "off",
    serviceToken: "service-secret-token",
    nodeEnv: "production",
  });
  await workerFetch(`${BASE}/v1/runs`);
  assert.equal(authorization(), null);
  assert.equal(cookieReads(), 0);
});

test("off mode outside production still attaches the service token", async () => {
  for (const nodeEnv of ["development", "test"]) {
    const { workerFetch, authorization } = harness({
      mode: "off",
      serviceToken: "service-secret-token",
      nodeEnv,
    });
    await workerFetch(`${BASE}/v1/runs`);
    assert.equal(authorization(), "Bearer service-secret-token", nodeEnv);
  }
});

test("off mode warns once, differently in production, and required mode never warns", async () => {
  const development = harness({
    mode: "off",
    serviceToken: "service-secret-token",
  });
  await development.workerFetch(`${BASE}/v1/a`);
  await development.workerFetch(`${BASE}/v1/b`);
  assert.equal(development.warnings.length, 1);
  assert.match(development.warnings[0] ?? "", /local development only/);
  assert.ok(!development.warnings[0]?.includes("service-secret-token"));

  const production = harness({ mode: "off", nodeEnv: "production" });
  await production.workerFetch(`${BASE}/v1/a`);
  assert.equal(production.warnings.length, 1);
  assert.match(production.warnings[0] ?? "", /SERVICE_TOKEN is ignored/);

  const required = harness();
  await required.workerFetch(`${BASE}/v1/a`);
  assert.deepEqual(required.warnings, []);
});

test("a worker URL with a username or password is reported once, without printing the URL", () => {
  const lines: string[] = [];
  const warn = createApiUrlWarning((line) => lines.push(line));
  warn("http://127.0.0.1:8090");
  assert.deepEqual(lines, []);
  warn("http://svc:hunter2@worker.internal:8090");
  warn("http://svc:hunter2@worker.internal:8090");
  assert.equal(lines.length, 1);
  const line: string = lines.join("\n");
  assert.match(line, /AGENTWATCH_API_URL/);
  assert.ok(!line.includes("hunter2") && !line.includes("svc"));
  warn("not a url");
  assert.equal(lines.length, 1);
});

test("worker calls check the base URL, so the userinfo misconfiguration is not silent", async () => {
  const checked: string[] = [];
  const workerFetch = createWorkerFetch({
    baseUrl: () => "http://svc:pw@worker.internal:8090",
    mode: () => "required",
    serviceToken: () => undefined,
    nodeEnv: () => "development",
    warnOffMode: () => {},
    warnApiUrl: (base) => checked.push(base),
    sessionToken: async () => "cookie-token",
    fetchImpl: async () => new Response("{}"),
  });
  await workerFetch("http://worker.internal:8090/v1/runs");
  assert.equal(checked.length, 1);
});
