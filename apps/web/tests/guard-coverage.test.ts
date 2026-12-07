import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";

// Next.js does not re-run layouts on client-side navigation, so the workspace layout's
// session check cannot be the only one. This reads the sources and fails when a page or
// route handler is added without its own check.

const APP = fileURLToPath(new URL("../app", import.meta.url));
const PAGE_GUARD = /\brequire(Page)?(Session|Admin|IdentityAdmin|Member)\(/;
const ADMIN_PAGE_GUARD = /\brequirePageAdmin\(|\brequireAdmin\(/;

function files(directory: string, name: RegExp): string[] {
  return readdirSync(directory).flatMap((entry) => {
    const full = path.join(directory, entry);
    return statSync(full).isDirectory()
      ? files(full, name)
      : name.test(entry)
        ? [full]
        : [];
  });
}
const relative = (file: string) => path.relative(APP, file);
const read = (file: string) => readFileSync(file, "utf8");

test("every workspace page checks the session itself", () => {
  const pages = files(path.join(APP, "(workspace)"), /^page\.tsx$/);
  assert.ok(pages.length >= 9);
  for (const page of pages)
    assert.match(read(page), PAGE_GUARD, `${relative(page)} has no guard`);
});

test("the admin-only pages require a platform admin", () => {
  for (const name of ["controls", "experiments", "quality", "design-system"])
    assert.match(
      read(path.join(APP, "(workspace)", name, "page.tsx")),
      ADMIN_PAGE_GUARD,
      name,
    );
});

test("every admin page requires a platform admin first", () => {
  const pages = files(path.join(APP, "(workspace)", "admin"), /^page\.tsx$/);
  assert.equal(
    pages.length,
    9,
    "admin, new enterprise, enterprise detail, overview, users, SDK keys, customer health, server load and audit pages",
  );
  for (const page of pages) {
    const source = read(page);
    // The page component itself; a Suspense body above it may load data after the guard ran.
    const component = source.slice(source.indexOf("export default"));
    // The identity variant also answers 404 with web auth off, where no account exists.
    assert.match(source, /\brequirePageIdentityAdmin\(/, relative(page));
    // The guard runs before the page reads anything from the worker.
    assert.ok(
      component.indexOf("requirePageIdentityAdmin(") <
        component.indexOf("await load") || !component.includes("await load"),
      `${relative(page)} loads data before its guard`,
    );
  }
});

test("every admin Server Action starts with the shared admin check", () => {
  const actions = read(path.join(APP, "..", "lib", "admin-actions-core.ts"));
  // Each action function awaits `refusal()` (the platform-admin session check) before any
  // identity call; this fails if a new action is added without it.
  const bodies = actions.split(/\n  async function /).slice(1);
  assert.ok(bodies.length >= 6);
  for (const body of bodies) {
    const name = body.slice(0, body.indexOf("("));
    if (name === "refusal") continue;
    assert.ok(
      body.indexOf("await refusal()") !== -1 &&
        body.indexOf("await refusal()") < body.indexOf("identity."),
      `${name} must check the admin session before any worker call`,
    );
  }
  const entry = read(path.join(APP, "..", "lib", "admin-actions.ts"));
  assert.match(entry, /^"use server";/);
  assert.doesNotMatch(entry, /export (const|let|var|function [a-z]+\()/);
});

test("every API route handler is wrapped in the shared route guard", () => {
  const routes = files(path.join(APP, "api"), /^route\.ts$/);
  assert.ok(routes.length >= 12);
  for (const route of routes) {
    const source = read(route);
    for (const method of ["GET", "POST", "PUT", "PATCH", "DELETE"]) {
      if (new RegExp(`export (async )?function ${method}\\b`).test(source))
        assert.fail(`${relative(route)} exports an unguarded ${method}`);
    }
    assert.match(
      source,
      /export const (GET|POST|PUT|PATCH|DELETE) = guardedRoute\(/,
      relative(route),
    );
  }
});

test("admin-only API routes ask for the admin access level", () => {
  for (const route of [
    "experiments/route.ts",
    "experiments/[kind]/artifact/route.ts",
    "insights/route.ts",
    "policies/concurrency/route.ts",
    "policies/concurrency/current/route.ts",
  ]) {
    const source = read(path.join(APP, "api", route));
    for (const call of source.match(/guardedRoute\([^,]+/g) ?? [])
      assert.match(call, /"admin"/, `${route}: ${call}`);
  }
});

test("the assistant route is open to any signed-in session and takes its scope from the session's role", () => {
  const source = read(path.join(APP, "api", "assistant", "route.ts"));
  for (const call of source.match(/guardedRoute\([^,]+/g) ?? [])
    assert.match(call, /"session"/, call);
  assert.doesNotMatch(source, /"admin"/);
  // A member gets the enterprise-only sources and tools; the request cannot choose otherwise.
  assert.match(source, /session\.user\.role !== "platform_admin"/);
  assert.match(source, /enterpriseSources\(\)/);
  assert.doesNotMatch(source, /searchParams|nextUrl|parsed\.data\.scope/);
});

test("the SDK wheel download is open to any signed-in session, with no path of its own", () => {
  const source = read(path.join(APP, "api", "sdk", "wheel", "route.ts"));
  assert.match(source, /guardedRoute\(\s*"session",/);
  assert.doesNotMatch(source, /"admin"/);
  // The file comes from the verified manifest; the route reads nothing from the request.
  assert.doesNotMatch(source, /searchParams|nextUrl|request\.|new URL/);
});
