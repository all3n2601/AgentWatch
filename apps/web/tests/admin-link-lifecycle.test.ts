import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

// The repo has no component test harness, so these read the component sources and guard the
// wiring of the one-time link display (the behaviour itself is checked in a browser). They
// mirror tests/key-token-lifecycle.test.ts for the SDK key notice.

const read = (name: string) =>
  readFileSync(
    new URL(`../components/pages/admin/${name}`, import.meta.url),
    "utf8",
  );
const LINK_FILES = [
  "use-revealed-link.ts",
  "link-notice.tsx",
  "invite-form.tsx",
  "user-table.tsx",
] as const;

test("a shown link is cleared when the page is hidden or restored from the cache", () => {
  const hook = read("use-revealed-link.ts");
  assert.match(hook, /addEventListener\("pagehide"/);
  assert.match(hook, /addEventListener\("pageshow"/);
  assert.match(hook, /event\.persisted/);
  assert.match(hook, /flushSync\(\(\) => setRevealed\(null\)\)/);
  assert.match(hook, /removeEventListener\("pagehide"/);
  assert.match(hook, /removeEventListener\("pageshow"/);
});

test("each link gets its own notice so copy state and focus reset", () => {
  assert.match(read("use-revealed-link.ts"), /sequence/);
  for (const file of ["invite-form.tsx", "user-table.tsx"])
    assert.match(
      read(file),
      /<LinkNotice\s+key=\{links\.revealed\.sequence\}/,
      file,
    );
  assert.match(read("link-notice.tsx"), /regionRef\.current\?\.focus\(\)/);
});

test("the link never reaches storage, cookies, history, the console or the server render", () => {
  for (const file of LINK_FILES) {
    const source = read(file);
    assert.doesNotMatch(
      source,
      /localStorage|sessionStorage|document\.cookie|history\.(push|replace)State|console\./,
      file,
    );
  }
  // The token lives in client state set from an action result, never from props or the URL.
  assert.doesNotMatch(read("invite-form.tsx"), /searchParams|useSearchParams/);
  assert.doesNotMatch(read("user-table.tsx"), /searchParams|useSearchParams/);
});

test("destructive and security actions open the confirm sheet before sending", () => {
  const users = read("user-table.tsx");
  assert.match(users, /flow\.ask\(\s*\{ user, action: "deactivate" \}/);
  assert.match(users, /flow\.ask\(\s*\{ user, action: "reset" \}/);
  assert.match(read("key-table.tsx"), /flow\.ask\(row,/);
  assert.match(read("status-control.tsx"), /flow\.ask\(true,/);
});
