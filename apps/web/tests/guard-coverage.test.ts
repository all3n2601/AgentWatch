import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";

// Next.js does not re-run layouts on client-side navigation, so the workspace layout's
// session check cannot be the only one. This reads the sources and fails when a page or
// route handler is added without its own check.

const APP = fileURLToPath(new URL("../app", import.meta.url));
const PAGE_GUARD = /\brequire(Page)?(Session|Admin|Member)\(/;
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
    "assistant/route.ts",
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
