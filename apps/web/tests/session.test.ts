import assert from "node:assert/strict";
import test from "node:test";
import type { IdentityResult, Me } from "../lib/identity-api";
import {
  AccountSuspendedError,
  createGuards,
  LOCAL_DEV_SESSION,
  resolveSession,
  WorkerUnavailableError,
  type Session,
} from "../lib/session-core";

const ADMIN_ME: Me = {
  user: {
    user_id: "11111111-1111-4111-8111-111111111111",
    email: "admin@example.test",
    role: "platform_admin",
    status: "active",
  },
  enterprise: null,
};
const MEMBER_ME: Me = {
  user: {
    user_id: "22222222-2222-4222-8222-222222222222",
    email: "member@example.test",
    role: "enterprise_member",
    status: "active",
  },
  enterprise: {
    enterprise_id: "33333333-3333-4333-8333-333333333333",
    name: "Acme",
    status: "active",
  },
};

function sessionOf(me: Me): Session {
  return { token: "token", ...me };
}

test("off mode returns a synthetic admin session without calling the worker", async () => {
  let called = false;
  const session = await resolveSession({
    mode: "off",
    readToken: async () => {
      called = true;
      return "token";
    },
    me: async () => {
      called = true;
      return { ok: true, data: ADMIN_ME };
    },
  });
  assert.equal(called, false);
  assert.equal(session?.user.role, "platform_admin");
  assert.equal(session?.enterprise, null);
  assert.deepEqual(session, LOCAL_DEV_SESSION);
});

test("the synthetic session is frozen and off mode warns through the injected logger", async () => {
  assert.ok(Object.isFrozen(LOCAL_DEV_SESSION));
  assert.ok(Object.isFrozen(LOCAL_DEV_SESSION.user));
  let warnings = 0;
  await resolveSession({
    mode: "off",
    readToken: async () => null,
    me: async () => ({ ok: true, data: ADMIN_ME }),
    warnOffMode: () => {
      warnings += 1;
    },
  });
  assert.equal(warnings, 1);
});

test("required mode without a cookie has no session and does not call the worker", async () => {
  let called = false;
  const session = await resolveSession({
    mode: "required",
    readToken: async () => null,
    me: async () => {
      called = true;
      return { ok: true, data: ADMIN_ME };
    },
  });
  assert.equal(session, null);
  assert.equal(called, false);
});

test("a valid cookie becomes a session with the worker's user and enterprise", async () => {
  const tokens: string[] = [];
  const session = await resolveSession({
    mode: "required",
    readToken: async () => "cookie-token",
    me: async (token) => {
      tokens.push(token);
      return { ok: true, data: MEMBER_ME };
    },
  });
  assert.deepEqual(tokens, ["cookie-token"]);
  assert.deepEqual(session, { token: "cookie-token", ...MEMBER_ME });
});

test("a worker 401 means no session", async () => {
  const session = await resolveSession({
    mode: "required",
    readToken: async () => "stale",
    me: async () => ({ ok: false, kind: "unauthenticated", message: "no" }),
  });
  assert.equal(session, null);
});

test("a worker 403 is a suspended account, not a plain sign-out", async () => {
  await assert.rejects(
    resolveSession({
      mode: "required",
      readToken: async () => "stale",
      me: async () => ({ ok: false, kind: "forbidden", message: "suspended" }),
    }),
    AccountSuspendedError,
  );
});

test("an unavailable or malformed worker answer throws instead of signing the user out", async () => {
  const failures: IdentityResult<Me>[] = [
    { ok: false, kind: "unavailable", message: "worker down" },
    { ok: false, kind: "invalid_response", message: "worker down" },
    {
      ok: false,
      kind: "rate_limited",
      message: "worker down",
      retryAfterSeconds: null,
    },
  ];
  for (const failure of failures)
    await assert.rejects(
      resolveSession({
        mode: "required",
        readToken: async () => "token",
        me: async () => failure,
      }),
      (error) =>
        error instanceof WorkerUnavailableError &&
        error.message.includes("worker down"),
      failure.ok ? "" : failure.kind,
    );
});

function guards(
  session: Session | null | Error,
  authMode: "required" | "off" = "required",
) {
  const api = createGuards({
    authMode: () => authMode,
    getSession: async () => {
      if (session instanceof Error) throw session;
      return session;
    },
    redirect: (url: string): never => {
      throw new Error(`redirect:${url}`);
    },
    notFound: (): never => {
      throw new Error("notFound");
    },
  });
  return { api };
}

test("requireSession returns the session or redirects to login with a safe next path", async () => {
  const signedIn = guards(sessionOf(MEMBER_ME)).api;
  assert.equal(
    (await signedIn.requireSession()).user.role,
    "enterprise_member",
  );

  const anonymous = guards(null).api;
  await assert.rejects(anonymous.requireSession("/runs?x=1"), {
    message: "redirect:/login?next=%2Fruns%3Fx%3D1",
  });
  await assert.rejects(anonymous.requireSession("//evil.test"), {
    message: "redirect:/login",
  });
  await assert.rejects(anonymous.requireSession(), {
    message: "redirect:/login",
  });
});

test("requireAdmin hides admin pages from members with notFound and sends anonymous users to login", async () => {
  assert.equal(
    (await guards(sessionOf(ADMIN_ME)).api.requireAdmin()).user.role,
    "platform_admin",
  );
  await assert.rejects(guards(sessionOf(MEMBER_ME)).api.requireAdmin(), {
    message: "notFound",
  });
  await assert.rejects(guards(null).api.requireAdmin("/admin"), {
    message: "redirect:/login?next=%2Fadmin",
  });
});

test("requireIdentityAdmin needs a real platform-admin session and answers 404 with web auth off", async () => {
  assert.equal(
    (await guards(sessionOf(ADMIN_ME)).api.requireIdentityAdmin()).user.role,
    "platform_admin",
  );
  await assert.rejects(
    guards(sessionOf(MEMBER_ME)).api.requireIdentityAdmin(),
    {
      message: "notFound",
    },
  );
  await assert.rejects(guards(null).api.requireIdentityAdmin("/admin"), {
    message: "redirect:/login?next=%2Fadmin",
  });
  // The synthetic local-development admin is not a worker user, so the admin area is hidden.
  await assert.rejects(
    guards(LOCAL_DEV_SESSION, "off").api.requireIdentityAdmin("/admin"),
    { message: "notFound" },
  );
  // Admin-only pages that read local files still accept it.
  assert.equal(
    (await guards(LOCAL_DEV_SESSION, "off").api.requireAdmin()).user.role,
    "platform_admin",
  );
});

test("requireMember sends an admin to /admin and anonymous users to login", async () => {
  assert.equal(
    (await guards(sessionOf(MEMBER_ME)).api.requireMember()).user.role,
    "enterprise_member",
  );
  await assert.rejects(guards(sessionOf(ADMIN_ME)).api.requireMember(), {
    message: "redirect:/admin",
  });
  await assert.rejects(guards(null).api.requireMember("/keys"), {
    message: "redirect:/login?next=%2Fkeys",
  });
});

test("a suspended account is sent to a login page that explains why, from every guard", async () => {
  const suspended = guards(new AccountSuspendedError()).api;
  for (const guard of [
    suspended.requireSession,
    suspended.requireAdmin,
    suspended.requireMember,
  ])
    await assert.rejects(guard("/runs"), {
      message: "redirect:/login?reason=suspended",
    });
});

test("guards pass an unreachable worker through instead of redirecting", async () => {
  const down = guards(new WorkerUnavailableError("worker down")).api;
  await assert.rejects(down.requireSession("/runs"), WorkerUnavailableError);
});
