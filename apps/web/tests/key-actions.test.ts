import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import type { IdentityApi, KeyOut } from "../lib/identity-api";
import {
  createKeyActions,
  KEY_NAME_MAX_LENGTH,
  KEY_REFUSAL_DETAILS,
  type CreateKeyState,
} from "../lib/key-actions-core";
import { WorkerUnavailableError, type Session } from "../lib/session-core";
import { formatKeyTime, loadOwnKeysWith, toKeyRows } from "../lib/own-keys";

const KEY_ID = "22222222-2222-4222-8222-222222222222";
const OTHER_KEY_ID = "33333333-3333-4333-8333-333333333333";
const ENTERPRISE_ID = "44444444-4444-4444-8444-444444444444";
const USER_ID = "11111111-1111-4111-8111-111111111111";
const SECRET_TOKEN = "awk_live_0123456789abcdefSECRET";

function sessionFor(role: Session["user"]["role"]): Session {
  return {
    token: "session-token",
    user: {
      user_id: USER_ID,
      email: "person@example.test",
      role,
      status: "active",
    },
    enterprise: null,
  };
}

function keyOut(overrides: Partial<KeyOut> = {}): KeyOut {
  return {
    key_id: KEY_ID,
    enterprise_id: ENTERPRISE_ID,
    name: "ci",
    visible_prefix: "awk_live_0123",
    created_by: USER_ID,
    created_at: "2026-12-01T09:30:00Z",
    last_used_at: null,
    revoked_at: null,
    ...overrides,
  };
}

type Identity = Pick<IdentityApi, "createOwnKey" | "revokeOwnKey">;

function harness({
  session = sessionFor("enterprise_member"),
  identity = {},
  requireSession,
}: {
  session?: Session;
  identity?: Partial<Identity>;
  requireSession?: () => Promise<Session>;
} = {}) {
  const calls: { method: string; args: unknown[] }[] = [];
  const refreshes: string[] = [];
  const record =
    <T>(method: string, value: T) =>
    async (...args: unknown[]) => {
      calls.push({ method, args });
      return value;
    };
  const api = {
    createOwnKey: record("createOwnKey", {
      ok: true as const,
      data: {
        key_id: KEY_ID,
        name: "ci",
        visible_prefix: "awk_live_0123",
        token: SECRET_TOKEN,
      },
    }),
    revokeOwnKey: record("revokeOwnKey", {
      ok: true as const,
      data: keyOut({ revoked_at: "2026-12-02T10:00:00Z" }),
    }),
    ...identity,
  } as unknown as Identity;
  const actions = createKeyActions({
    identity: api,
    requireSession: requireSession ?? (async () => session),
    refresh: () => refreshes.push("refresh"),
  });
  return { actions, calls, refreshes };
}

const IDLE: CreateKeyState = { status: "idle" };
function form(fields: Record<string, string>) {
  const data = new FormData();
  for (const [key, value] of Object.entries(fields)) data.set(key, value);
  return data;
}
const create = (h: ReturnType<typeof harness>, name: string) =>
  h.actions.create(IDLE, form({ name }));

function failure(kind: string, message = "worker said no") {
  return async () => ({ ok: false as const, kind, message }) as never;
}

test("a member creates a key and the token is returned once with the prefix", async () => {
  const h = harness();
  const state = await create(h, "  ci  ");
  assert.deepEqual(state, {
    status: "created",
    name: "ci",
    visiblePrefix: "awk_live_0123",
    token: SECRET_TOKEN,
  });
  assert.deepEqual(h.calls, [{ method: "createOwnKey", args: ["ci"] }]);
  assert.deepEqual(h.refreshes, ["refresh"]);
});

test("an admin session is refused for create and revoke without any worker call", async () => {
  const h = harness({ session: sessionFor("platform_admin") });
  const created = await create(h, "ci");
  assert.equal(created.status, "error");
  assert.match((created as { message: string }).message, /admin dashboard/i);
  const revoked = await h.actions.revoke(KEY_ID);
  assert.equal(revoked.status, "error");
  assert.match((revoked as { message: string }).message, /admin dashboard/i);
  assert.deepEqual(h.calls, []);
  assert.deepEqual(h.refreshes, []);
});

test("each action re-checks the session, and a redirect from the guard stops it", async () => {
  let checks = 0;
  const h = harness({
    requireSession: async () => {
      checks += 1;
      throw new Error("NEXT_REDIRECT");
    },
  });
  await assert.rejects(create(h, "ci"), /NEXT_REDIRECT/);
  await assert.rejects(h.actions.revoke(KEY_ID), /NEXT_REDIRECT/);
  assert.equal(checks, 2);
  assert.deepEqual(h.calls, []);
});

test("an unreachable sign-in service is reported, not thrown", async () => {
  const h = harness({
    requireSession: async () => {
      throw new WorkerUnavailableError("timeout");
    },
  });
  const created = await create(h, "ci");
  assert.equal(created.status, "error");
  assert.match((created as { message: string }).message, /unavailable/i);
  const revoked = await h.actions.revoke(KEY_ID);
  assert.equal(revoked.status, "error");
  assert.deepEqual(h.calls, []);
});

test("a 409 is the account's state, not the name: a general error that keeps the typed name", async () => {
  // The worker has no unique-name rule; its 409s are a deactivated creator or a suspended
  // enterprise, so no conflict marks the name field or talks about the name.
  const cases: [string, RegExp][] = [
    [KEY_REFUSAL_DETAILS.userDeactivated, /account has been deactivated/],
    [KEY_REFUSAL_DETAILS.enterpriseSuspended, /enterprise is suspended/],
    ["Some other conflict", /cannot create SDK keys right now/],
  ];
  for (const [detail, pattern] of cases) {
    const h = harness({
      identity: { createOwnKey: failure("conflict", detail) },
    });
    const state = await create(h, "ci");
    assert.equal(state.status, "error", detail);
    if (state.status !== "error") continue;
    assert.equal(state.field, undefined, detail);
    assert.equal(state.name, "ci");
    assert.match(state.message, pattern);
    assert.match(state.message, /Contact your administrator/);
    assert.doesNotMatch(state.message, /already exists/);
    assert.deepEqual(h.refreshes, []);
  }
});

test("a blank or over-long name is rejected before the worker is called", async () => {
  const h = harness();
  for (const name of ["", "   "]) {
    const state = await create(h, name);
    assert.equal(state.status, "error");
    assert.equal((state as { field?: string }).field, "name");
  }
  const long = await create(h, "x".repeat(KEY_NAME_MAX_LENGTH + 1));
  assert.equal(long.status, "error");
  assert.equal((long as { field?: string }).field, "name");
  assert.equal(
    (await create(h, "x".repeat(KEY_NAME_MAX_LENGTH))).status,
    "created",
  );
  assert.equal(h.calls.length, 1);
  assert.equal((await h.actions.create(IDLE, new FormData())).status, "error");
});

test("the key name limit counts code points, as the worker does", async () => {
  const h = harness();
  // 80 emoji are 160 UTF-16 code units but 80 characters to the worker.
  const emoji = (count: number) => "\u{1F511}".repeat(count);
  assert.equal((await create(h, emoji(KEY_NAME_MAX_LENGTH))).status, "created");
  const long = await create(h, emoji(KEY_NAME_MAX_LENGTH + 1));
  assert.equal(long.status, "error");
  assert.equal((long as { field?: string }).field, "name");
  assert.equal(h.calls.length, 1);
});

test("create failures read as text and never contain a token", async () => {
  for (const kind of [
    "unauthenticated",
    "forbidden",
    "invalid_request",
    "rate_limited",
    "unavailable",
    "invalid_response",
    "not_found",
  ]) {
    const h = harness({ identity: { createOwnKey: failure(kind, "detail") } });
    const state = await create(h, "ci");
    assert.equal(state.status, "error", kind);
    assert.ok(
      (state as { message: string }).message.length > 0,
      `${kind} has a message`,
    );
    assert.ok(!JSON.stringify(state).includes(SECRET_TOKEN));
  }
});

test("revoking a key that exists succeeds and refreshes the list", async () => {
  const h = harness();
  assert.deepEqual(await h.actions.revoke(KEY_ID), { status: "revoked" });
  assert.deepEqual(h.calls, [{ method: "revokeOwnKey", args: [KEY_ID] }]);
  assert.deepEqual(h.refreshes, ["refresh"]);
});

test("revoking another enterprise's key id surfaces the worker 404 as key not found", async () => {
  const h = harness({ identity: { revokeOwnKey: failure("not_found") } });
  const result = await h.actions.revoke(OTHER_KEY_ID);
  assert.deepEqual(result, {
    status: "error",
    reason: "not_found",
    message: "Key not found.",
  });
  // The list may be stale (the key was removed elsewhere), so it is refreshed.
  assert.deepEqual(h.refreshes, ["refresh"]);
});

test("a malformed key id is not sent to the worker", async () => {
  const h = harness();
  const result = await h.actions.revoke("../admin/keys");
  assert.equal(result.status, "error");
  assert.equal((result as { reason?: string }).reason, "not_found");
  assert.deepEqual(h.calls, []);
});

test("other revoke failures are worded for the user and do not refresh", async () => {
  for (const kind of [
    "unavailable",
    "forbidden",
    "unauthenticated",
    "rate_limited",
  ]) {
    const h = harness({ identity: { revokeOwnKey: failure(kind) } });
    const result = await h.actions.revoke(KEY_ID);
    assert.equal(result.status, "error", kind);
    assert.equal((result as { reason?: string }).reason, "failed", kind);
    assert.deepEqual(h.refreshes, [], kind);
  }
});

test("the key list is prefix-only: a created token never appears in the next load", async () => {
  const created = harness();
  const state = await create(created, "ci");
  assert.equal(state.status, "created");
  // The worker's list response, as the identity client parses it, has no token field; the
  // view model is built from exactly those fields and drops the rest.
  const listed = await loadOwnKeysWith({
    listOwnKeys: async () => ({
      ok: true,
      data: { keys: [keyOut()] },
    }),
  });
  assert.equal(listed.status, "ok");
  const serialized = JSON.stringify(listed);
  assert.ok(!serialized.includes(SECRET_TOKEN));
  assert.ok(
    !serialized.includes(ENTERPRISE_ID),
    "enterprise id stays on the server",
  );
  assert.ok(serialized.includes("awk_live_0123"));
});

test("the list loader reports an unreadable worker as unavailable, distinct from an empty list", async () => {
  const empty = await loadOwnKeysWith({
    listOwnKeys: async () => ({ ok: true, data: { keys: [] } }),
  });
  assert.deepEqual(empty, { status: "ok", keys: [] });
  const down = await loadOwnKeysWith({
    listOwnKeys: failure(
      "unavailable",
      "The identity API could not be reached.",
    ),
  });
  assert.equal(down.status, "unavailable");
  const denied = await loadOwnKeysWith({
    listOwnKeys: failure("forbidden"),
  });
  assert.equal(denied.status, "unavailable");
  assert.match((denied as { message: string }).message, /./);
});

test("key rows show active keys first, then revoked ones, newest first", () => {
  const rows = toKeyRows([
    keyOut({
      key_id: OTHER_KEY_ID,
      name: "old",
      created_at: "2026-11-01T00:00:00Z",
      revoked_at: "2026-11-02T00:00:00Z",
    }),
    keyOut({
      key_id: KEY_ID,
      name: "first",
      created_at: "2026-11-05T00:00:00Z",
    }),
    keyOut({
      key_id: "55555555-5555-4555-8555-555555555555",
      name: "second",
      created_at: "2026-12-01T00:00:00Z",
      last_used_at: "2026-12-02T08:00:00Z",
    }),
  ]);
  assert.deepEqual(
    rows.map((row) => row.name),
    ["second", "first", "old"],
  );
  assert.deepEqual(
    rows.map((row) => row.revoked),
    [false, false, true],
  );
  assert.equal(rows[0].lastUsedAt, "2026-12-02T08:00:00Z");
  assert.equal(rows[1].lastUsedAt, null);
  assert.equal(rows[2].revokedAt, "2026-11-02T00:00:00Z");
});

test("key times are fixed UTC text, so the server and browser render the same", () => {
  assert.equal(formatKeyTime("2026-12-02T09:05:00Z"), "2026-12-02 09:05 UTC");
  assert.equal(
    formatKeyTime("2026-12-02T09:05:00+02:00"),
    "2026-12-02 07:05 UTC",
  );
  assert.equal(formatKeyTime("not a date"), "unknown");
});

test("the bound Server Actions are a use-server module that checks the session itself", () => {
  const source = readFileSync(
    new URL("../lib/key-actions.ts", import.meta.url),
    "utf8",
  );
  assert.match(source, /^"use server";/);
  assert.match(source, /requireSession: \(\) => requireSession\(/);
  const exported = [...source.matchAll(/^export (?:async )?function (\w+)/gm)];
  assert.deepEqual(
    exported.map((match) => match[1]),
    ["createKeyAction", "revokeKeyAction"],
  );
});
