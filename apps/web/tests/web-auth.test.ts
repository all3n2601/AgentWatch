import assert from "node:assert/strict";
import test from "node:test";
import {
  createOffModeWarning,
  safeNextPath,
  SESSION_COOKIE,
  sessionCookieOptions,
  webAuthMode,
} from "../lib/web-auth";

test("safeNextPath keeps a same-site relative path with its query", () => {
  assert.equal(safeNextPath("/runs?x=1"), "/runs?x=1");
  assert.equal(safeNextPath("/runs/abc#timeline"), "/runs/abc#timeline");
  assert.equal(safeNextPath("/"), "/");
});

test("safeNextPath refuses anything that could leave the site", () => {
  for (const raw of [
    "//evil.test",
    "https://evil.test",
    "/\\evil.test",
    "/runs\\..\\evil",
    "javascript:1",
    "runs",
    "/\t/evil.test",
    "/\n/evil.test",
    "/%0d/ok-but-control-char-is-literal\r",
    "",
    null,
    undefined,
  ])
    assert.equal(safeNextPath(raw), "/", String(raw));
  assert.equal(safeNextPath(`/${"a".repeat(3000)}`), "/");
});

test("the session cookie is HttpOnly, SameSite=Lax and lives until the session expires", () => {
  const now = new Date("2026-12-02T10:00:00Z");
  const options = sessionCookieOptions(new Date("2026-12-02T11:00:00Z"), {
    now,
    nodeEnv: "development",
  });
  assert.equal(SESSION_COOKIE, "aw_session");
  assert.deepEqual(options, {
    httpOnly: true,
    sameSite: "lax",
    secure: false,
    path: "/",
    maxAge: 3600,
  });
});

test("the session cookie is Secure in production and never has a negative lifetime", () => {
  const now = new Date("2026-12-02T10:00:00Z");
  const options = sessionCookieOptions(new Date("2026-12-02T09:00:00Z"), {
    now,
    nodeEnv: "production",
  });
  assert.equal(options.secure, true);
  assert.equal(options.maxAge, 0);
});

test("web auth is required unless explicitly turned off", () => {
  assert.equal(webAuthMode({}), "required");
  assert.equal(webAuthMode({ AGENTWATCH_WEB_AUTH: "" }), "required");
  assert.equal(webAuthMode({ AGENTWATCH_WEB_AUTH: "required" }), "required");
  assert.equal(webAuthMode({ AGENTWATCH_WEB_AUTH: "off" }), "off");
});

test("an unknown web auth mode fails closed instead of opening the app", () => {
  assert.throws(
    () => webAuthMode({ AGENTWATCH_WEB_AUTH: "disabled" }),
    /AGENTWATCH_WEB_AUTH/,
  );
  assert.throws(() => webAuthMode({ AGENTWATCH_WEB_AUTH: "OFF" }), /off/);
});

test("the off-mode warning logs once per instance and names the production behaviour", () => {
  const lines: string[] = [];
  const warn = createOffModeWarning(
    (line) => lines.push(line),
    () => "development",
  );
  warn();
  warn();
  assert.equal(lines.length, 1);
  assert.match(lines[0] ?? "", /local development only/);

  const production: string[] = [];
  createOffModeWarning(
    (line) => production.push(line),
    () => "production",
  )();
  assert.match(production[0] ?? "", /production build/);
  assert.match(production[0] ?? "", /AGENTWATCH_SERVICE_TOKEN is ignored/);
});
