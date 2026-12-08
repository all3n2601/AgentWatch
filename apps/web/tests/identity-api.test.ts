import assert from "node:assert/strict";
import test from "node:test";
import {
  scriptedCustomerHealth,
  scriptedServerLoad,
} from "../e2e/fixtures/admin-analysis";
import { createIdentityApi } from "../lib/identity-api";

const BASE = "http://worker.test:8090";
const USER = {
  user_id: "11111111-1111-4111-8111-111111111111",
  email: "admin@example.test",
  role: "platform_admin",
  status: "active",
};
const SESSION = {
  session_token: "session-secret",
  expires_at: "2026-12-03T10:00:00.123456Z",
  user: USER,
};
const NEW_PASSWORD = "correct horse battery staple";

type Call = { url: string; init: RequestInit };

function clientReturning(
  respond: (call: Call) => Response | Promise<Response>,
  options?: { timeoutMs?: number },
) {
  const calls: Call[] = [];
  const api = createIdentityApi(
    BASE,
    async (input, init) => {
      const call = { url: String(input), init: init ?? {} };
      calls.push(call);
      return respond(call);
    },
    options,
  );
  return { api, calls };
}

const json = (body: unknown, status = 200, headers: HeadersInit = {}) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", ...headers },
  });

const header = (call: Call, name: string) =>
  new Headers(call.init.headers).get(name);

test("login posts the credentials and parses the session", async () => {
  const { api, calls } = clientReturning(() => json(SESSION));
  const result = await api.login("admin@example.test", NEW_PASSWORD);
  assert.equal(result.ok, true);
  if (!result.ok) return;
  assert.equal(result.data.session_token, "session-secret");
  assert.equal(result.data.user.role, "platform_admin");
  assert.equal(calls[0]?.url, `${BASE}/v1/auth/login`);
  assert.equal(calls[0]?.init.method, "POST");
  assert.equal(calls[0]?.init.cache, "no-store");
  assert.equal(header(calls[0]!, "content-type"), "application/json");
  assert.deepEqual(JSON.parse(String(calls[0]?.init.body)), {
    email: "admin@example.test",
    password: NEW_PASSWORD,
  });
});

test("accept-invite and reset-password send token and password", async () => {
  const { api, calls } = clientReturning(() => json(SESSION, 201));
  assert.equal((await api.acceptInvite("invite-token", NEW_PASSWORD)).ok, true);
  assert.equal((await api.resetPassword("reset-token", NEW_PASSWORD)).ok, true);
  assert.equal(calls[0]?.url, `${BASE}/v1/auth/accept-invite`);
  assert.equal(calls[1]?.url, `${BASE}/v1/auth/reset-password`);
  assert.deepEqual(JSON.parse(String(calls[0]?.init.body)), {
    token: "invite-token",
    password: NEW_PASSWORD,
  });
  assert.deepEqual(JSON.parse(String(calls[1]?.init.body)), {
    token: "reset-token",
    password: NEW_PASSWORD,
  });
});

test("me and logout present the explicit session token", async () => {
  const { api, calls } = clientReturning((call) =>
    call.url.endsWith("/me")
      ? json({ user: USER, enterprise: null })
      : new Response(null, { status: 204 }),
  );
  const me = await api.me("session-secret");
  assert.equal(me.ok && me.data.enterprise, null);
  assert.equal(header(calls[0]!, "authorization"), "Bearer session-secret");
  const out = await api.logout("session-secret");
  assert.deepEqual(out, { ok: true, data: null });
  assert.equal(calls[1]?.init.method, "POST");
  assert.equal(header(calls[1]!, "authorization"), "Bearer session-secret");
});

test("a member's me carries the enterprise reference", async () => {
  const { api } = clientReturning(() =>
    json({
      user: { ...USER, role: "enterprise_member" },
      enterprise: {
        enterprise_id: "33333333-3333-4333-8333-333333333333",
        name: "Acme",
        status: "suspended",
      },
    }),
  );
  const me = await api.me("t");
  assert.equal(me.ok && me.data.enterprise?.status, "suspended");
});

test("statuses map to failure kinds and keep the worker's message", async () => {
  const cases: [number, string][] = [
    [401, "unauthenticated"],
    [403, "forbidden"],
    [404, "not_found"],
    [409, "conflict"],
    [400, "invalid_request"],
    [422, "invalid_request"],
    [500, "unavailable"],
    [503, "unavailable"],
  ];
  for (const [status, kind] of cases) {
    const { api } = clientReturning(() =>
      json({ detail: "worker words" }, status),
    );
    const result = await api.login("a@b.test", NEW_PASSWORD);
    assert.equal(result.ok, false);
    if (result.ok) continue;
    assert.equal(result.kind, kind, String(status));
    if (kind !== "unavailable") assert.match(result.message, /worker words/);
  }
});

test("a 429 carries Retry-After as retryAfterSeconds", async () => {
  const { api } = clientReturning(() =>
    json({ detail: "Too many attempts" }, 429, { "Retry-After": "30" }),
  );
  const result = await api.login("a@b.test", NEW_PASSWORD);
  assert.equal(result.ok, false);
  if (result.ok) return;
  assert.equal(result.kind, "rate_limited");
  assert.equal(result.kind === "rate_limited" && result.retryAfterSeconds, 30);
});

test("a 429 without a usable Retry-After still reports rate limiting", async () => {
  for (const headers of [{}, { "Retry-After": "soon" }] as HeadersInit[]) {
    const { api } = clientReturning(() => json({ detail: "x" }, 429, headers));
    const result = await api.login("a@b.test", NEW_PASSWORD);
    assert.equal(!result.ok && result.kind, "rate_limited");
    assert.equal(
      !result.ok && result.kind === "rate_limited" && result.retryAfterSeconds,
      null,
    );
  }
});

test("validation issues become one readable message without request values", async () => {
  const { api } = clientReturning(() =>
    json(
      {
        detail: [
          {
            loc: ["body", "password"],
            msg: "too short",
            type: "string_too_short",
          },
        ],
      },
      422,
    ),
  );
  const result = await api.acceptInvite("t", "short");
  assert.equal(!result.ok && result.kind, "invalid_request");
  assert.match(!result.ok ? result.message : "", /password: too short/);
});

test("a connection failure is unavailable and never echoes the password", async () => {
  const { api } = clientReturning(() => {
    throw new TypeError(`fetch failed for ${NEW_PASSWORD}`);
  });
  const result = await api.login("a@b.test", NEW_PASSWORD);
  assert.equal(!result.ok && result.kind, "unavailable");
  assert.ok(!JSON.stringify(result).includes(NEW_PASSWORD));
});

test("a request that outlives the timeout is unavailable", async () => {
  const { api } = clientReturning(
    (call) =>
      new Promise<Response>((_, reject) => {
        // AbortSignal.timeout's timer does not keep the process alive; hold a handle, as
        // an open connection would, or the test can end before the abort ("event loop
        // has already resolved") and cancel every later test in this file.
        const connection = setInterval(() => {}, 1_000);
        (call.init.signal as AbortSignal).addEventListener("abort", () => {
          clearInterval(connection);
          reject(new DOMException("aborted", "TimeoutError"));
        });
      }),
    { timeoutMs: 20 },
  );
  const result = await api.me("t");
  assert.equal(!result.ok && result.kind, "unavailable");
  assert.match(!result.ok ? result.message : "", /did not respond/);
});

test("a body that is not JSON or not the contract is invalid_response", async () => {
  const notJson = clientReturning(
    () => new Response("<html>", { status: 200 }),
  );
  const result = await notJson.api.login("a@b.test", NEW_PASSWORD);
  assert.equal(!result.ok && result.kind, "invalid_response");

  const wrongShape = clientReturning(() => json({ session_token: 1 }));
  const wrong = await wrongShape.api.login("a@b.test", NEW_PASSWORD);
  assert.equal(!wrong.ok && wrong.kind, "invalid_response");
  assert.ok(!JSON.stringify(wrong).includes(NEW_PASSWORD));
});

test("admin and enterprise routes use the openapi paths, methods and bodies", async () => {
  const enterpriseId = "33333333-3333-4333-8333-333333333333";
  const userId = "44444444-4444-4444-8444-444444444444";
  const keyId = "55555555-5555-4555-8555-555555555555";
  const enterprise = {
    enterprise_id: enterpriseId,
    name: "Acme",
    slug: "acme",
    status: "active",
    created_at: "2026-12-02T10:00:00Z",
  };
  const adminUser = {
    ...USER,
    enterprise_id: null,
    created_at: "2026-12-02T10:00:00Z",
  };
  const key = {
    key_id: keyId,
    enterprise_id: enterpriseId,
    name: "ci",
    visible_prefix: "aw_abcd",
    created_by: null,
    created_at: "2026-12-02T10:00:00Z",
    last_used_at: null,
    revoked_at: null,
  };
  const invite = {
    token: "invite-secret",
    email: "x@example.test",
    expires_at: "2026-12-09T10:00:00Z",
  };
  const responses: Record<string, unknown> = {
    "GET /v1/admin/enterprises": {
      enterprises: [
        {
          ...enterprise,
          run_count: 2,
          last_run_at: null,
          user_count: 1,
          active_key_count: 1,
          declared_gpu_count: null,
          declared_node_count: null,
        },
      ],
    },
    "POST /v1/admin/enterprises": enterprise,
    [`PATCH /v1/admin/enterprises/${enterpriseId}`]: enterprise,
    [`GET /v1/admin/enterprises/${enterpriseId}/keys`]: { keys: [key] },
    [`GET /v1/admin/users?enterprise=${enterpriseId}`]: { users: [adminUser] },
    "GET /v1/admin/users": { users: [adminUser] },
    [`PATCH /v1/admin/users/${userId}`]: { ...adminUser, keys_revoked: 0 },
    [`POST /v1/admin/users/${userId}/password-reset`]: invite,
    "POST /v1/admin/invites": invite,
    [`POST /v1/admin/keys/${keyId}/revoke`]: key,
    "GET /v1/admin/audit?limit=50": {
      events: [
        {
          event_id: 7,
          at: "2026-12-02T10:00:00Z",
          actor_user_id: null,
          enterprise_id: null,
          action: "login",
          target: null,
          detail: {},
        },
      ],
      next_cursor: null,
    },
    "GET /v1/admin/audit?before=7&limit=20": { events: [], next_cursor: null },
    "GET /v1/enterprise/keys": { keys: [key] },
    "POST /v1/enterprise/keys": {
      key_id: keyId,
      name: "ci",
      visible_prefix: "aw_abcd",
      token: "key-secret",
    },
    [`POST /v1/enterprise/keys/${keyId}/revoke`]: key,
  };
  const { api, calls } = clientReturning((call) => {
    const route = `${call.init.method ?? "GET"} ${call.url.slice(BASE.length)}`;
    return route in responses
      ? json(responses[route])
      : json({ detail: `unexpected ${route}` }, 500);
  });

  const results = [
    await api.listEnterprises(),
    await api.createEnterprise({ name: "Acme", slug: "acme" }),
    await api.setEnterpriseStatus(enterpriseId, "suspended"),
    await api.listEnterpriseKeys(enterpriseId),
    await api.listUsers(),
    await api.listUsers(enterpriseId),
    await api.setUserStatus(userId, "deactivated"),
    await api.createPasswordReset(userId),
    await api.createInvite({
      email: "x@example.test",
      role: "enterprise_member",
      enterprise_id: enterpriseId,
    }),
    await api.revokeAnyKey(keyId),
    await api.audit(),
    await api.audit({ before: 7, limit: 20 }),
    await api.listOwnKeys(),
    await api.createOwnKey("ci"),
    await api.revokeOwnKey(keyId),
  ];
  for (const result of results)
    assert.equal(result.ok, true, JSON.stringify(result));
  const body = (index: number) => JSON.parse(String(calls[index]?.init.body));
  assert.deepEqual(body(1), { name: "Acme", slug: "acme" });
  assert.deepEqual(body(2), { status: "suspended" });
  assert.deepEqual(body(6), { status: "deactivated" });
  assert.deepEqual(body(8), {
    email: "x@example.test",
    role: "enterprise_member",
    enterprise_id: enterpriseId,
  });
  assert.deepEqual(body(13), { name: "ci" });
  assert.equal(calls[7]?.init.body, undefined);
});

test("identifiers are encoded into paths so they cannot add path segments", async () => {
  const { api, calls } = clientReturning(() => json({ keys: [] }));
  await api.listEnterpriseKeys("../admin/users");
  assert.equal(
    calls[0]?.url,
    `${BASE}/v1/admin/enterprises/..%2Fadmin%2Fusers/keys`,
  );
});

test("the admin analyses read their openapi paths and reject a drifted shape", async () => {
  const now = new Date("2026-12-03T12:00:00Z");
  const { api, calls } = clientReturning((call) =>
    json(
      call.url.includes("customer-health")
        ? scriptedCustomerHealth(now)
        : scriptedServerLoad(now, 30),
    ),
  );
  const health = await api.customerHealth();
  assert.equal(health.ok, true);
  assert.equal(calls[0]?.url, `${BASE}/v1/admin/analysis/customer-health`);
  assert.equal(calls[0]?.init.method, "GET");
  const load = await api.serverLoad(30);
  assert.equal(load.ok && load.data.window.days, 30);
  assert.equal(calls[1]?.url, `${BASE}/v1/admin/analysis/server-load?days=30`);

  const drifted = clientReturning(() =>
    json({ ...scriptedServerLoad(now), totals: { records: -1 } }),
  );
  const refused = await drifted.api.serverLoad(90);
  assert.equal(!refused.ok && refused.kind, "invalid_response");
  const forbidden = clientReturning(() => json({ detail: "Forbidden" }, 403));
  const denied = await forbidden.api.customerHealth();
  assert.equal(!denied.ok && denied.kind, "forbidden");
});

test("a trailing slash on the base URL does not double up", async () => {
  const calls: string[] = [];
  const api = createIdentityApi(`${BASE}//`, async (input) => {
    calls.push(String(input));
    return json({ user: USER, enterprise: null });
  });
  await api.me("t");
  assert.equal(calls[0], `${BASE}/v1/auth/me`);
});

test("deactivating with revokeKeys sends revoke_keys and parses the revoked count", async () => {
  const userId = "11111111-1111-4111-8111-111111111111";
  const changed = {
    ...USER,
    status: "deactivated",
    enterprise_id: null,
    created_at: "2026-12-02T10:00:00Z",
    keys_revoked: 2,
  };
  const { api, calls } = clientReturning(() => json(changed));
  const result = await api.setUserStatus(userId, "deactivated", {
    revokeKeys: true,
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  assert.equal(result.data.keys_revoked, 2);
  assert.equal(calls[0]?.url, `${BASE}/v1/admin/users/${userId}`);
  assert.equal(calls[0]?.init.method, "PATCH");
  assert.deepEqual(JSON.parse(String(calls[0]?.init.body)), {
    status: "deactivated",
    revoke_keys: true,
  });
});

test("signing a user out everywhere posts to the sessions route without a body", async () => {
  const userId = "11111111-1111-4111-8111-111111111111";
  const { api, calls } = clientReturning(() =>
    json({
      ...USER,
      enterprise_id: null,
      created_at: "2026-12-02T10:00:00Z",
      sessions_revoked: 3,
    }),
  );
  const result = await api.revokeUserSessions(userId);
  assert.equal(result.ok, true);
  if (!result.ok) return;
  assert.equal(result.data.sessions_revoked, 3);
  assert.equal(
    calls[0]?.url,
    `${BASE}/v1/admin/users/${userId}/sessions/revoke`,
  );
  assert.equal(calls[0]?.init.method, "POST");
  assert.equal(calls[0]?.init.body, undefined);
});

test("change password sends both passwords and keeps a wrong current password a 400", async () => {
  const { api, calls } = clientReturning((call) =>
    JSON.parse(String(call.init.body)).current_password === "right"
      ? json({ other_sessions_revoked: 1 })
      : json({ detail: "Current password is incorrect" }, 400),
  );
  const changed = await api.changePassword("right", NEW_PASSWORD);
  assert.deepEqual(changed, { ok: true, data: { other_sessions_revoked: 1 } });
  assert.equal(calls[0]?.url, `${BASE}/v1/auth/change-password`);
  assert.equal(calls[0]?.init.method, "POST");
  assert.deepEqual(JSON.parse(String(calls[0]?.init.body)), {
    current_password: "right",
    new_password: NEW_PASSWORD,
  });
  const wrong = await api.changePassword("wrong", NEW_PASSWORD);
  assert.deepEqual(wrong, {
    ok: false,
    kind: "invalid_request",
    message: "Current password is incorrect",
  });
});
