import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import test from "node:test";

const WEB_ROOT = path.resolve(import.meta.dirname, "..");
const BRAND_DIR = path.join(WEB_ROOT, "public/brand");
const VARIANTS = ["dark", "light", "monochrome"] as const;

test("brand mark only references icon files that exist", () => {
  const source = readFileSync(
    path.join(WEB_ROOT, "components/shell/brand-mark.tsx"),
    "utf8",
  );
  const files = [...source.matchAll(/src="\/brand\/([\w-]+\.svg)"/g)].map(
    (match) => match[1],
  );
  assert.deepEqual(files.sort(), [
    "agentwatch-icon-dark.svg",
    "agentwatch-icon-light.svg",
  ]);
  for (const file of files) assert.ok(existsSync(path.join(BRAND_DIR, file)));
});

test("every brand icon is named AgentWatch for assistive technology", () => {
  for (const variant of VARIANTS) {
    const svg = readFileSync(
      path.join(BRAND_DIR, `agentwatch-icon-${variant}.svg`),
      "utf8",
    );
    assert.match(svg, /aria-label="AgentWatch"/);
  }
});

test("the favicon follows the browser colour scheme", () => {
  const svg = readFileSync(path.join(WEB_ROOT, "app/icon.svg"), "utf8");
  assert.match(svg, /prefers-color-scheme:dark/);
});
