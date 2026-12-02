import assert from "node:assert/strict";
import test from "node:test";
import { createRouteGuard } from "../lib/route-guard-core";
import {
  AccountSuspendedError,
  LOCAL_DEV_SESSION,
  WorkerUnavailableError,
  type Session,
} from "../lib/session-core";

const ADMIN: Session = {
  token: "admin-token",
  user: {
    user_id: "11111111-1111-4111-8111-111111111111",
    email: "admin@example.test",
    role: "platform_admin",
    status: "active",
  },
  enterprise: null,
};
const MEMBER: Session = {
  token: "member-token",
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

function setup(getSession: () => Promise<Session | null>) {
  const calls: Session[] = [];
  const guard = createRouteGuard({ getSession });
  const handler = async (_request: Request, _context: unknown, s: Session) => {
    calls.push(s);
    return Response.json({ ok: true });
  };
  return { calls, guard, handler };
}
const REQUEST = new Request("http://web.test/api/x");

test("without a valid session the handler never runs and the answer is 401", async () => {
  const { calls, guard, handler } = setup(async () => null);
  for (const access of ["session", "admin"] as const) {
    const response = await guard(access, handler)(REQUEST, {});
    assert.equal(response.status, 401);
    assert.equal(response.headers.get("cache-control"), "no-store");
    assert.deepEqual(await response.json(), {
      error: "Sign in to continue.",
      kind: "unauthenticated",
    });
  }
  assert.equal(calls.length, 0);
});

test("a member is refused an admin-only route with 403 before the handler runs", async () => {
  let handlerRan = false;
  const guard = createRouteGuard({ getSession: async () => MEMBER });
  const response = await guard("admin", async () => {
    handlerRan = true;
    return Response.json({});
  })(REQUEST, {});
  assert.equal(response.status, 403);
  assert.deepEqual(await response.json(), {
    error: "This account cannot use that.",
    kind: "forbidden",
  });
  assert.equal(handlerRan, false);
});

test("a member may use a session-only route and receives its own session", async () => {
  const { calls, guard, handler } = setup(async () => MEMBER);
  const response = await guard("session", handler)(REQUEST, {});
  assert.equal(response.status, 200);
  assert.deepEqual(calls, [MEMBER]);
});

test("a platform admin may use both kinds of route, and so may the local dev session", async () => {
  for (const session of [ADMIN, LOCAL_DEV_SESSION]) {
    const { calls, guard, handler } = setup(async () => session);
    assert.equal((await guard("admin", handler)(REQUEST, {})).status, 200);
    assert.equal((await guard("session", handler)(REQUEST, {})).status, 200);
    assert.equal(calls.length, 2);
  }
});

test("the route's own context is passed through untouched", async () => {
  const guard = createRouteGuard({ getSession: async () => ADMIN });
  const context = { params: Promise.resolve({ runId: "abc" }) };
  let seen: unknown;
  await guard("session", async (_request, received: typeof context) => {
    seen = received;
    return Response.json({});
  })(REQUEST, context);
  assert.equal(seen, context);
});

test("a suspended account is 403 and an unreachable worker is 503, never a sign-out", async () => {
  const suspended = setup(async () => {
    throw new AccountSuspendedError();
  });
  const refused = await suspended.guard("session", suspended.handler)(
    REQUEST,
    {},
  );
  assert.equal(refused.status, 403);
  assert.equal((await refused.json()).kind, "suspended");

  const down = setup(async () => {
    throw new WorkerUnavailableError("down");
  });
  const unavailable = await down.guard("session", down.handler)(REQUEST, {});
  assert.equal(unavailable.status, 503);
  assert.equal((await unavailable.json()).kind, "unavailable");
  assert.equal(suspended.calls.length + down.calls.length, 0);
});

test("an unexpected failure while resolving the session is not swallowed", async () => {
  const { guard, handler } = setup(async () => {
    throw new Error("boom");
  });
  await assert.rejects(() => guard("session", handler)(REQUEST, {}), /boom/);
});
