import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { decideProxy, SESSION_REASON } from "../lib/proxy-core";

const base = { mode: "required" as const, hasSessionCookie: false };

test("a visitor without a cookie is sent to login with the page they wanted", () => {
  assert.deepEqual(
    decideProxy({ ...base, pathname: "/runs", search: "?run=abc" }),
    { kind: "redirect", location: "/login?next=%2Fruns%3Frun%3Dabc" },
  );
});

test("a visitor without a cookie who asks for the root address is shown the landing page there", () => {
  assert.deepEqual(decideProxy({ ...base, pathname: "/", search: "" }), {
    kind: "rewrite",
    location: "/welcome",
    nextPath: "/",
  });
  // Only the root itself: a deeper page, or the root with a query, still follows the sign-in rule.
  assert.equal(
    decideProxy({ ...base, pathname: "/runs", search: "" }).kind,
    "redirect",
  );
  // A signed-in visitor, and web auth off, keep the app at the root.
  assert.equal(
    decideProxy({ ...base, hasSessionCookie: true, pathname: "/", search: "" })
      .kind,
    "next",
  );
  assert.equal(
    decideProxy({ ...base, mode: "off", pathname: "/", search: "" }).kind,
    "next",
  );
});

test("the landing, sign-in, invite and reset pages stay reachable without a cookie", () => {
  for (const pathname of [
    "/welcome",
    "/login",
    "/accept-invite",
    "/reset-password",
  ])
    assert.equal(
      decideProxy({ ...base, pathname, search: "?token=t" }).kind,
      "next",
      pathname,
    );
});

test("a path that only starts like a public page is not public", () => {
  for (const pathname of [
    "/login/x",
    "/login.evil",
    "/accept-invites",
    "/welcome/x",
  ])
    assert.equal(
      decideProxy({ ...base, pathname, search: "" }).kind,
      "redirect",
      pathname,
    );
});

test("API calls without a cookie get 401 instead of a login page", () => {
  assert.deepEqual(
    decideProxy({ ...base, pathname: "/api/live/runs", search: "" }),
    { kind: "unauthorized" },
  );
});

test("a cookie lets the request through; the page re-checks it with the worker", () => {
  const decision = decideProxy({
    ...base,
    hasSessionCookie: true,
    pathname: "/runs",
    search: "",
  });
  assert.equal(decision.kind, "next");
});

test("every request carries its own path so a layout can send an expired session back to it", () => {
  const decision = decideProxy({
    ...base,
    hasSessionCookie: true,
    pathname: "/runs",
    search: "?tab=timeline",
  });
  assert.deepEqual(decision, {
    kind: "next",
    nextPath: "/runs?tab=timeline",
    clearSessionCookie: false,
  });
});

test("web auth off never redirects", () => {
  assert.equal(
    decideProxy({ ...base, mode: "off", pathname: "/runs", search: "" }).kind,
    "next",
  );
});

test("the suspended login page clears the stale session cookie", () => {
  const decision = decideProxy({
    ...base,
    hasSessionCookie: true,
    pathname: "/login",
    search: `?reason=${SESSION_REASON.suspended}`,
  });
  assert.deepEqual(decision, {
    kind: "next",
    nextPath: "/login?reason=suspended",
    clearSessionCookie: true,
  });
  const other = decideProxy({
    ...base,
    hasSessionCookie: true,
    pathname: "/login",
    search: "?reason=other",
  });
  assert.equal(other.kind === "next" && other.clearSessionCookie, false);
});

test("the matcher skips Next internals and static assets but not pages or APIs", () => {
  // The matcher must be a literal in proxy.ts for Next, so it is read back from the source.
  const source = readFileSync(new URL("../proxy.ts", import.meta.url), "utf8");
  const literal = /matcher:\s*\[\s*"((?:[^"\\]|\\.)*)"/.exec(source)?.[1];
  assert.ok(literal, "proxy.ts has a literal matcher");
  const matcher = new RegExp(`^${JSON.parse(`"${literal}"`)}$`);
  for (const path of ["/", "/runs", "/api/live/runs", "/login"])
    assert.ok(matcher.test(path), path);
  for (const path of [
    "/_next/static/chunks/a.js",
    "/_next/image",
    "/favicon.ico",
    "/scenes/campus.glb",
    "/logo.svg",
  ])
    assert.ok(!matcher.test(path), path);
});
