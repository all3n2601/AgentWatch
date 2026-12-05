import assert from "node:assert/strict";
import test from "node:test";
import {
  createAccountActions,
  CURRENT_PASSWORD_INCORRECT,
  MAX_NEW_PASSWORD_LENGTH,
  NEW_PASSWORD_UNCHANGED,
  type ChangePasswordState,
} from "../lib/account-actions-core";
import type { IdentityApi } from "../lib/identity-api";
import { WorkerUnavailableError, type Session } from "../lib/session-core";

// Synthetic passwords; none is a real credential.
const CURRENT = "current-password-TEST-1";
const NEXT = "next-password-TEST-2";
const IDLE: ChangePasswordState = { status: "idle" };

function sessionFor(role: Session["user"]["role"]): Session {
  return {
    token: "session-token",
    user: {
      user_id: "11111111-1111-4111-8111-111111111111",
      email: "person@example.test",
      role,
      status: "active",
    },
    enterprise: null,
  };
}

type Outcome = Awaited<ReturnType<IdentityApi["changePassword"]>>;

function harness({
  outcome = { ok: true, data: { other_sessions_revoked: 0 } },
  requireSession,
}: {
  outcome?: Outcome;
  requireSession?: () => Promise<Session>;
} = {}) {
  const calls: unknown[][] = [];
  const actions = createAccountActions({
    identity: {
      changePassword: async (...args: [string, string]) => {
        calls.push(args);
        return outcome;
      },
    },
    requireSession:
      requireSession ?? (async () => sessionFor("enterprise_member")),
  });
  return { actions, calls };
}

const form = (fields: Record<string, string>) => {
  const data = new FormData();
  for (const [key, value] of Object.entries(fields)) data.set(key, value);
  return data;
};
const filled = (overrides: Record<string, string> = {}) =>
  form({
    currentPassword: CURRENT,
    newPassword: NEXT,
    confirmPassword: NEXT,
    ...overrides,
  });

/** No state the form keeps may hold a password the user typed. */
function assertNoPassword(state: ChangePasswordState) {
  const text = JSON.stringify(state);
  for (const secret of [CURRENT, NEXT]) assert.ok(!text.includes(secret));
}

test("a change sends both passwords and says how many other sessions ended", async () => {
  const { actions, calls } = harness({
    outcome: { ok: true, data: { other_sessions_revoked: 2 } },
  });
  const state = await actions.changePassword(IDLE, filled());
  assert.deepEqual(calls, [[CURRENT, NEXT]]);
  assert.equal(state.status, "changed");
  assert.match(
    state.status === "changed" ? state.message : "",
    /2 other sessions were signed out; you stay signed in here/,
  );
  assertNoPassword(state);

  const alone = await harness().actions.changePassword(IDLE, filled());
  assert.match(
    alone.status === "changed" ? alone.message : "",
    /no other sessions/,
  );
  const one = await harness({
    outcome: { ok: true, data: { other_sessions_revoked: 1 } },
  }).actions.changePassword(IDLE, filled());
  assert.match(
    one.status === "changed" ? one.message : "",
    /1 other session was signed out/,
  );
});

test("the form is checked before any worker call, each problem naming its field", async () => {
  const cases: [Record<string, string>, string, RegExp][] = [
    [{ currentPassword: "" }, "currentPassword", /current password/i],
    [
      { newPassword: "short-11ch", confirmPassword: "short-11ch" },
      "newPassword",
      /at least 12/,
    ],
    [
      {
        newPassword: "x".repeat(MAX_NEW_PASSWORD_LENGTH + 1),
        confirmPassword: "x".repeat(MAX_NEW_PASSWORD_LENGTH + 1),
      },
      "newPassword",
      /at most 256/,
    ],
    [{ confirmPassword: "different-TEST-3" }, "confirmPassword", /match/],
    [
      { newPassword: CURRENT, confirmPassword: CURRENT },
      "newPassword",
      /differs/,
    ],
  ];
  for (const [overrides, field, pattern] of cases) {
    const { actions, calls } = harness();
    const state = await actions.changePassword(IDLE, filled(overrides));
    assert.equal(state.status, "error", field);
    if (state.status !== "error") continue;
    assert.equal(state.field, field);
    assert.match(state.message, pattern);
    assert.deepEqual(calls, []);
    assertNoPassword(state);
  }
});

test("new password lengths count code points, as the worker's Python len() does", async () => {
  // Each key emoji is one code point but two UTF-16 code units (JavaScript's `length`).
  const emoji = (count: number) => "\u{1F511}".repeat(count);
  const attempt = async (newPassword: string) => {
    const { actions, calls } = harness();
    const state = await actions.changePassword(
      IDLE,
      filled({ newPassword, confirmPassword: newPassword }),
    );
    return { state, calls };
  };

  // 130 code points (260 code units) is within the worker's 256 and is sent.
  const long = await attempt(emoji(130));
  assert.equal(long.state.status, "changed");
  assert.equal(long.calls.length, 1);
  assert.equal((await attempt(emoji(MAX_NEW_PASSWORD_LENGTH))).calls.length, 1);

  // 257 code points is over the limit; 6 code points (12 code units) is under the minimum.
  for (const [password, pattern] of [
    [emoji(MAX_NEW_PASSWORD_LENGTH + 1), /at most 256/],
    [emoji(6), /at least 12/],
  ] as const) {
    const { state, calls } = await attempt(password);
    assert.equal(state.status, "error");
    if (state.status === "error") {
      assert.equal(state.field, "newPassword");
      assert.match(state.message, pattern);
    }
    assert.deepEqual(calls, []);
  }
  assert.equal((await attempt(emoji(12))).calls.length, 1);
});

test("a wrong current password marks that field and says how to recover", async () => {
  const { actions } = harness({
    outcome: {
      ok: false,
      kind: "invalid_request",
      message: CURRENT_PASSWORD_INCORRECT,
    },
  });
  const state = await actions.changePassword(IDLE, filled());
  assert.equal(state.status, "error");
  if (state.status !== "error") return;
  assert.equal(state.field, "currentPassword");
  assert.match(state.message, /current password is incorrect/i);
  assert.match(state.message, /reset link/);
});

test("the worker refusing an unchanged password asks for a different one", async () => {
  // The form's own check passes (the fields differ), so only the worker's refusal is tested.
  const { actions, calls } = harness({
    outcome: {
      ok: false,
      kind: "invalid_request",
      message: NEW_PASSWORD_UNCHANGED,
    },
  });
  const state = await actions.changePassword(IDLE, filled());
  assert.equal(calls.length, 1);
  assert.deepEqual(state, {
    status: "error",
    message: "Choose a new password that differs from your current one.",
    field: "newPassword",
  });
});

test("worker failures map to actionable wording and never echo a password", async () => {
  const cases: [Outcome, RegExp, string | undefined][] = [
    [
      {
        ok: false,
        kind: "rate_limited",
        message: "Too many attempts",
        retryAfterSeconds: 900,
      },
      /Try again in 15 minutes.*same limit as failed sign-ins/,
      undefined,
    ],
    [
      {
        ok: false,
        kind: "rate_limited",
        message: "Too many attempts",
        retryAfterSeconds: 2,
      },
      /Try again in 2 seconds/,
      undefined,
    ],
    [
      {
        ok: false,
        kind: "rate_limited",
        message: "x",
        retryAfterSeconds: null,
      },
      /Try again later/,
      undefined,
    ],
    [
      {
        ok: false,
        kind: "invalid_request",
        message: "new_password: String should have at most 256 characters",
      },
      /at most 256/,
      "newPassword",
    ],
    [
      { ok: false, kind: "unauthenticated", message: "x" },
      /Sign in again/,
      undefined,
    ],
    [
      { ok: false, kind: "forbidden", message: "x" },
      /cannot change its password/,
      undefined,
    ],
    [
      { ok: false, kind: "unavailable", message: "HTTP 500" },
      /unavailable right now/,
      undefined,
    ],
    [
      { ok: false, kind: "invalid_response", message: "contract" },
      /unavailable right now/,
      undefined,
    ],
  ];
  for (const [outcome, pattern, field] of cases) {
    const state = await harness({ outcome }).actions.changePassword(
      IDLE,
      filled(),
    );
    assert.equal(state.status, "error", outcome.ok ? "" : outcome.kind);
    if (state.status !== "error") continue;
    assert.match(state.message, pattern);
    assert.equal(state.field, field);
    assertNoPassword(state);
  }
});

test("the session guard runs first: a redirect stops the action, an outage is reported", async () => {
  const signedOut = new Error("NEXT_REDIRECT");
  const stopped = harness({
    requireSession: async () => {
      throw signedOut;
    },
  });
  await assert.rejects(
    stopped.actions.changePassword(IDLE, filled()),
    signedOut,
  );
  assert.deepEqual(stopped.calls, []);

  const down = harness({
    requireSession: async () => {
      throw new WorkerUnavailableError("down");
    },
  });
  const state = await down.actions.changePassword(IDLE, filled());
  assert.equal(state.status, "error");
  assert.match(state.status === "error" ? state.message : "", /unavailable/);
  assert.deepEqual(down.calls, []);
});

test("a platform admin may change their own password too", async () => {
  const { actions, calls } = harness({
    requireSession: async () => sessionFor("platform_admin"),
  });
  const state = await actions.changePassword(IDLE, filled());
  assert.equal(state.status, "changed");
  assert.equal(calls.length, 1);
});
