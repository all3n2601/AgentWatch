import assert from "node:assert/strict";
import test from "node:test";
import { probeWorker } from "../lib/stack-probe";

const json = (status: number, body: unknown) =>
  (async () =>
    new Response(JSON.stringify(body), {
      status,
      headers: { "content-type": "application/json" },
    })) as unknown as typeof fetch;

/** A clock that moves 40 ms each time it is read, so the elapsed time is exact. */
function steppedClock() {
  let now = 1000;
  return () => (now += 40);
}

test("a healthy answer is ok with the elapsed time from the monotonic clock", async () => {
  const result = await probeWorker("http://api.test/", {
    fetchImpl: json(200, { status: "ready", storage: "postgresql" }),
    clock: steppedClock(),
  });
  assert.deepEqual(result, { state: "ok", elapsedMs: 40 });
});

test("the probe asks for the route under the base URL without a doubled slash", async () => {
  let asked = "";
  await probeWorker("http://api.test//", {
    fetchImpl: (async (input: RequestInfo | URL) => {
      asked = String(input);
      return new Response(JSON.stringify({ status: "ready" }));
    }) as typeof fetch,
  });
  assert.equal(asked, "http://api.test/readyz");
});

test("a 503 from readyz is the database being unavailable, not an unreachable worker", async () => {
  const result = await probeWorker("http://api.test", {
    fetchImpl: json(503, { detail: "Database unavailable" }),
    clock: steppedClock(),
  });
  assert.deepEqual(result, { state: "unavailable", elapsedMs: 40 });
});

test("a 404 from the platform, as Cloud Run gives a reserved path, is never reported as ok", async () => {
  const result = await probeWorker("http://api.test", {
    fetchImpl: (async () =>
      new Response("<html>Not Found</html>", {
        status: 404,
      })) as unknown as typeof fetch,
    clock: steppedClock(),
  });
  assert.deepEqual(result, {
    state: "unexpected",
    elapsedMs: 40,
    httpStatus: 404,
  });
});

test("a 503 that is not the worker's own database answer is unexpected, not a database outage", async () => {
  const result = await probeWorker("http://api.test", {
    fetchImpl: (async () =>
      new Response("Service Unavailable", {
        status: 503,
      })) as unknown as typeof fetch,
    clock: steppedClock(),
  });
  assert.deepEqual(result, {
    state: "unexpected",
    elapsedMs: 40,
    httpStatus: 503,
  });
});

test("another status, or a 200 with the wrong body, is unexpected", async () => {
  const status = await probeWorker("http://api.test", {
    fetchImpl: json(500, { detail: "boom" }),
    clock: steppedClock(),
  });
  assert.deepEqual(status, {
    state: "unexpected",
    elapsedMs: 40,
    httpStatus: 500,
  });
  const body = await probeWorker("http://api.test", {
    fetchImpl: json(200, { status: "ok" }),
    clock: steppedClock(),
  });
  assert.deepEqual(body, {
    state: "unexpected",
    elapsedMs: 40,
    httpStatus: 200,
  });
  const notJson = await probeWorker("http://api.test", {
    fetchImpl: (async () => new Response("<html>")) as unknown as typeof fetch,
    clock: steppedClock(),
  });
  assert.equal(notJson.state, "unexpected");
});

test("a network error or a timeout is unreachable and has no elapsed time", async () => {
  const refused = await probeWorker("http://api.test", {
    fetchImpl: (async () => {
      throw new TypeError("fetch failed");
    }) as typeof fetch,
  });
  assert.deepEqual(refused, { state: "unreachable" });
  const slow = await probeWorker("http://api.test", {
    timeoutMs: 5,
    fetchImpl: ((_input: RequestInfo | URL, init?: RequestInit) =>
      new Promise((_resolve, reject) => {
        init?.signal?.addEventListener("abort", () =>
          reject(init.signal?.reason),
        );
      })) as typeof fetch,
  });
  assert.deepEqual(slow, { state: "unreachable" });
});
