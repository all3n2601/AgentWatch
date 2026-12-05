import assert from "node:assert/strict";
import test from "node:test";
import {
  createAuthActions,
  type AuthFormState,
  type CookieJar,
} from "../lib/auth-actions-core";
import type { IdentityApi, SessionOut } from "../lib/identity-api";
import { SESSION_COOKIE } from "../lib/web-auth";

const NOW = new Date("2026-12-02T12:00:00Z");
const EXPIRES_AT = "2026-12-02T20:00:00Z";
const EIGHT_HOURS_S = 8 * 3600;
const STRONG_PASSWORD = "correct horse battery";

function sessionFor(role: SessionOut["user"]["role"]): SessionOut {
  return {
    session_token: "worker-session-token",
    expires_at: EXPIRES_AT,
    user: {
      user_id: "11111111-1111-4111-8111-111111111111",
      email: "person@example.test",
      role,
      status: "active",
    },
  };
}

type Result<T> = Awaited<ReturnType<IdentityApi["login"]>> & { data?: T };
const ok = (
  role: SessionOut["user"]["role"] = "enterprise_member",
): Result<SessionOut> => ({
  ok: true,
  data: sessionFor(role),
});

function form(fields: Record<string, string>) {
  const data = new FormData();
  for (const [key, value] of Object.entries(fields)) data.set(key, value);
  return data;
}

class Redirected extends Error {
  constructor(readonly location: string) {
    super(`redirect:${location}`);
  }
}

function harness(overrides: Partial<IdentityApi> = {}, cookie?: string) {
  const store = new Map<string, string>(
    cookie ? [[SESSION_COOKIE, cookie]] : [],
  );
  const setCalls: { name: string; value: string; options: unknown }[] = [];
  const calls: { method: string; args: unknown[] }[] = [];
  const logs: string[] = [];
  const jar: CookieJar = {
    get: (name) => store.get(name),
    set: (name, value, options) => {
      setCalls.push({ name, value, options });
      store.set(name, value);
    },
    delete: (name) => void store.delete(name),
  };
  const record =
    <T>(method: string, value: T) =>
    async (...args: unknown[]) => {
      calls.push({ method, args });
      return value;
    };
  const identity = {
    login: record("login", ok()),
    acceptInvite: record("acceptInvite", ok()),
    resetPassword: record("resetPassword", ok()),
    logout: record("logout", { ok: true as const, data: null }),
    ...overrides,
  } as unknown as Pick<
    IdentityApi,
    "login" | "acceptInvite" | "resetPassword" | "logout"
  >;
  const actions = createAuthActions({
    identity,
    cookies: jar,
    redirect: (location): never => {
      throw new Redirected(location);
    },
    now: () => NOW,
    nodeEnv: () => "production",
    log: (message) => logs.push(message),
  });
  return { actions, store, setCalls, calls, logs };
}

const IDLE: AuthFormState = { status: "idle" };
const login = (h: ReturnType<typeof harness>, fields: Record<string, string>) =>
  h.actions.login(IDLE, form(fields));
const CREDENTIALS = {
  email: "person@example.test",
  password: "hunter2-secret",
};

async function redirectOf(promise: Promise<unknown>) {
  try {
    await promise;
  } catch (error) {
    if (error instanceof Redirected) return error.location;
    throw error;
  }
  assert.fail("expected a redirect");
}

test("a wrong password shows a generic error, sets no cookie and does not echo the password", async () => {
  const h = harness({
    login: async () => ({
      ok: false,
      kind: "unauthenticated",
      message: "Invalid email or password",
    }),
  });
  const state = await login(h, CREDENTIALS);
  assert.deepEqual(state, {
    status: "error",
    message: "The email or password is incorrect.",
    field: "credentials",
    email: "person@example.test",
  });
  assert.equal(h.setCalls.length, 0);
  assert.ok(!JSON.stringify(state).includes(CREDENTIALS.password));
  assert.deepEqual(h.logs, []);
});

test("a rate-limited sign-in says when to retry", async () => {
  const h = harness({
    login: async () => ({
      ok: false,
      kind: "rate_limited",
      message: "Too many attempts",
      retryAfterSeconds: 42,
    }),
  });
  const state = await login(h, CREDENTIALS);
  assert.equal(state.status, "error");
  assert.equal(state.status === "error" && state.retryAfterSeconds, 42);
  assert.match(state.status === "error" ? state.message : "", /42 seconds/);

  const unknown = await harness({
    login: async () => ({
      ok: false,
      kind: "rate_limited",
      message: "x",
      retryAfterSeconds: null,
    }),
  }).actions.login(IDLE, form(CREDENTIALS));
  assert.match(unknown.status === "error" ? unknown.message : "", /Try again/);
  assert.equal(
    unknown.status === "error" && unknown.retryAfterSeconds,
    undefined,
  );
});

test("a worker outage is described as unavailable, not as a wrong password", async () => {
  for (const kind of ["unavailable", "invalid_response"] as const) {
    const h = harness({
      login: async () => ({ ok: false, kind, message: "worker down" }),
    });
    const state = await login(h, CREDENTIALS);
    assert.equal(state.status, "error", kind);
    const message = state.status === "error" ? state.message : "";
    assert.match(message, /Sign-in is unavailable/);
    assert.doesNotMatch(message, /incorrect/);
    assert.equal(h.setCalls.length, 0);
  }
});

test("missing fields are rejected before the worker is called", async () => {
  const h = harness();
  const state = await login(h, { email: "", password: "" });
  assert.equal(state.status === "error" && state.field, "email");
  const noPassword = await login(h, { email: "a@b.test", password: "" });
  assert.equal(noPassword.status === "error" && noPassword.field, "password");
  assert.equal(h.calls.length, 0);
});

test("a successful sign-in sets an HttpOnly cookie that ends with the worker session and redirects", async () => {
  const h = harness();
  const location = await redirectOf(login(h, CREDENTIALS));
  assert.equal(location, "/");
  assert.deepEqual(h.setCalls, [
    {
      name: SESSION_COOKIE,
      value: "worker-session-token",
      options: {
        httpOnly: true,
        sameSite: "lax",
        secure: true,
        path: "/",
        maxAge: EIGHT_HOURS_S,
      },
    },
  ]);
  assert.deepEqual(h.calls[0], {
    method: "login",
    args: ["person@example.test", "hunter2-secret"],
  });
});

test("the email is trimmed but the password is sent exactly as typed", async () => {
  const h = harness();
  await redirectOf(
    login(h, { email: "  person@example.test ", password: " spaced pass " }),
  );
  assert.deepEqual(h.calls[0].args, ["person@example.test", " spaced pass "]);
});

test("sign-in lands an admin on /admin and a member on /, unless a safe next path was asked for", async () => {
  const admin = harness({ login: async () => ok("platform_admin") });
  assert.equal(await redirectOf(login(admin, CREDENTIALS)), "/admin");
  assert.equal(
    await redirectOf(
      login(harness(), { ...CREDENTIALS, next: "/runs?run=abc" }),
    ),
    "/runs?run=abc",
  );
  assert.equal(
    await redirectOf(login(admin, { ...CREDENTIALS, next: "/compare" })),
    "/compare",
  );
});

test("a hostile next path falls back to the role's landing page", async () => {
  for (const next of [
    "https://evil.test",
    "//evil.test",
    "/\\evil.test",
    "evil",
    "/\t/evil.test",
  ]) {
    assert.equal(
      await redirectOf(login(harness(), { ...CREDENTIALS, next })),
      "/",
      next,
    );
    assert.equal(
      await redirectOf(
        login(harness({ login: async () => ok("platform_admin") }), {
          ...CREDENTIALS,
          next,
        }),
      ),
      "/admin",
      next,
    );
  }
});

test("a session that expires already is not stored as a cookie that lasts", async () => {
  const h = harness({
    login: async () => ({
      ok: true,
      data: {
        ...sessionFor("enterprise_member"),
        expires_at: "2026-12-02T11:00:00Z",
      },
    }),
  });
  await redirectOf(login(h, CREDENTIALS));
  assert.equal((h.setCalls[0].options as { maxAge: number }).maxAge, 0);
});

test("accepting an invite signs the new user in and sends the token and password to the worker", async () => {
  const h = harness();
  const location = await redirectOf(
    h.actions.acceptInvite(
      IDLE,
      form({
        token: "invite-token",
        password: STRONG_PASSWORD,
        confirmPassword: STRONG_PASSWORD,
      }),
    ),
  );
  assert.equal(location, "/");
  assert.deepEqual(h.calls, [
    { method: "acceptInvite", args: ["invite-token", STRONG_PASSWORD] },
  ]);
  assert.equal(h.setCalls[0].name, SESSION_COOKIE);
  assert.equal(h.setCalls[0].value, "worker-session-token");
});

test("a reset signs the user in and lands an admin on /admin", async () => {
  const h = harness({ resetPassword: async () => ok("platform_admin") });
  const location = await redirectOf(
    h.actions.resetPassword(
      IDLE,
      form({
        token: "reset-token",
        password: STRONG_PASSWORD,
        confirmPassword: STRONG_PASSWORD,
      }),
    ),
  );
  assert.equal(location, "/admin");
  assert.equal(h.setCalls.length, 1);
});

test("set-password forms reject a mismatch, a short password and a missing token before calling the worker", async () => {
  const h = harness();
  const mismatch = await h.actions.acceptInvite(
    IDLE,
    form({
      token: "t",
      password: STRONG_PASSWORD,
      confirmPassword: "different pass!",
    }),
  );
  assert.equal(
    mismatch.status === "error" && mismatch.field,
    "confirmPassword",
  );
  const short = await h.actions.acceptInvite(
    IDLE,
    form({ token: "t", password: "short", confirmPassword: "short" }),
  );
  assert.equal(short.status === "error" && short.field, "password");
  assert.match(short.status === "error" ? short.message : "", /at least 12/);
  const noToken = await h.actions.resetPassword(
    IDLE,
    form({ password: STRONG_PASSWORD, confirmPassword: STRONG_PASSWORD }),
  );
  assert.equal(noToken.status, "error");
  assert.equal(h.calls.length, 0);
  assert.equal(h.setCalls.length, 0);
});

test("set-password forms count the minimum in code points, as the worker does", async () => {
  // Six key emoji are 12 UTF-16 code units but 6 characters to the worker's Python len().
  const six = "\u{1F511}".repeat(6);
  const h = harness();
  const short = await h.actions.acceptInvite(
    IDLE,
    form({ token: "t", password: six, confirmPassword: six }),
  );
  assert.equal(short.status === "error" && short.field, "password");
  assert.match(short.status === "error" ? short.message : "", /at least 12/);
  const shortReset = await h.actions.resetPassword(
    IDLE,
    form({ token: "t", password: six, confirmPassword: six }),
  );
  assert.equal(shortReset.status === "error" && shortReset.field, "password");
  assert.equal(h.calls.length, 0);

  const twelve = "\u{1F511}".repeat(12);
  await redirectOf(
    h.actions.acceptInvite(
      IDLE,
      form({ token: "t", password: twelve, confirmPassword: twelve }),
    ),
  );
  assert.deepEqual(h.calls, [{ method: "acceptInvite", args: ["t", twelve] }]);
});

test("an expired or used invite shows the worker's reason and keeps the form usable", async () => {
  const h = harness({
    acceptInvite: async () => ({
      ok: false,
      kind: "invalid_request",
      message: "Invite is invalid or expired",
    }),
  });
  const state = await h.actions.acceptInvite(
    IDLE,
    form({
      token: "t",
      password: STRONG_PASSWORD,
      confirmPassword: STRONG_PASSWORD,
    }),
  );
  assert.deepEqual(state, {
    status: "error",
    message: "Invite is invalid or expired",
  });
  assert.equal(h.setCalls.length, 0);
});

test("neither password nor token appears in an error state or log line", async () => {
  const h = harness({
    resetPassword: async () => ({
      ok: false,
      kind: "unavailable",
      message: "The identity API could not be reached.",
    }),
  });
  const state = await h.actions.resetPassword(
    IDLE,
    form({
      token: "secret-reset-token",
      password: STRONG_PASSWORD,
      confirmPassword: STRONG_PASSWORD,
    }),
  );
  const everything = JSON.stringify([state, h.logs]);
  assert.ok(!everything.includes(STRONG_PASSWORD));
  assert.ok(!everything.includes("secret-reset-token"));
});

test("sign-out asks the worker to revoke the session, clears the cookie and goes to login", async () => {
  const h = harness({}, "worker-session-token");
  assert.equal(await redirectOf(h.actions.logout()), "/login");
  assert.deepEqual(h.calls, [
    { method: "logout", args: ["worker-session-token"] },
  ]);
  assert.equal(h.store.has(SESSION_COOKIE), false);
});

test("sign-out clears the cookie even when the worker refuses or is unreachable", async () => {
  for (const kind of ["forbidden", "unauthenticated", "unavailable"] as const) {
    const h = harness(
      { logout: async () => ({ ok: false, kind, message: "no" }) },
      "worker-session-token",
    );
    assert.equal(await redirectOf(h.actions.logout()), "/login", kind);
    assert.equal(h.store.has(SESSION_COOKIE), false, kind);
    assert.ok(
      h.logs.every((line) => !line.includes("worker-session-token")),
      kind,
    );
  }
});

test("sign-out clears the cookie even when the worker call throws", async () => {
  const h = harness(
    {
      logout: async () => {
        throw new Error("boom");
      },
    },
    "worker-session-token",
  );
  assert.equal(await redirectOf(h.actions.logout()), "/login");
  assert.equal(h.store.has(SESSION_COOKIE), false);
});

test("sign-out without a cookie still redirects without calling the worker", async () => {
  const h = harness();
  assert.equal(await redirectOf(h.actions.logout()), "/login");
  assert.equal(h.calls.length, 0);
});
