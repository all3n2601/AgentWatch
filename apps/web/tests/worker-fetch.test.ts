import assert from "node:assert/strict";
import test from "node:test";
import { createWorkerFetch } from "../lib/worker-fetch-core";
import type { WebAuthMode } from "../lib/web-auth";

const BASE = "http://127.0.0.1:8090";

function harness({
  mode = "required",
  cookie = "cookie-token",
  serviceToken,
  base = BASE,
}: {
  mode?: WebAuthMode;
  cookie?: string | null;
  serviceToken?: string;
  base?: string;
} = {}) {
  const calls: { url: string; init: RequestInit | undefined }[] = [];
  let cookieReads = 0;
  const workerFetch = createWorkerFetch({
    baseUrl: () => base,
    mode: () => mode,
    serviceToken: () => serviceToken,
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
  return { workerFetch, calls, authorization, cookieReads: () => cookieReads };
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
