import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

// The one-time key token is held in client component state, and the repository has no
// component test harness. These read the sources for the lifecycle rules that keep the
// secret from outliving what the user was shown; the behaviour is also checked in a browser.

const read = (name: string) =>
  readFileSync(
    new URL(`../components/pages/settings/${name}`, import.meta.url),
    "utf8",
  );

test("each created key gets its own notice, so copy state and focus reset between keys", () => {
  const manager = read("key-manager.tsx");
  assert.match(manager, /<NewKeyNotice\s+key=\{revealed\.sequence\}/);
  assert.match(manager, /shownCount\.current \+= 1/);
  // The notice takes focus when it mounts, which a remount per key makes happen every time.
  assert.match(read("new-key-notice.tsx"), /regionRef\.current\?\.focus\(\)/);
});

test("the token is cleared when the page is hidden or restored from the back-forward cache", () => {
  const manager = read("key-manager.tsx");
  assert.match(manager, /addEventListener\("pagehide"/);
  assert.match(manager, /addEventListener\("pageshow"/);
  assert.match(manager, /event\.persisted/);
  assert.match(manager, /flushSync\(\(\) => setRevealed\(null\)\)/);
  assert.match(manager, /removeEventListener\("pagehide"/);
});

test("the token is never written to storage, the URL or the console", () => {
  for (const file of ["key-manager.tsx", "new-key-notice.tsx", "key-list.tsx"])
    assert.doesNotMatch(
      read(file),
      /localStorage|sessionStorage|document\.cookie|history\.(push|replace)State|console\./,
      file,
    );
});

test("focus returns to the name field after dismissing, to the status line after a revoke and to the opener after a cancel", () => {
  assert.match(read("key-manager.tsx"), /nameRef\.current\?\.focus\(\)/);
  const list = read("key-list.tsx");
  assert.match(list, /onCloseAutoFocus=\{onCloseFocus\}/);
  assert.match(list, /statusRef\.current\?\.focus\(\)/);
  assert.match(list, /openerRef\.current\?\.focus\(\)/);
});
