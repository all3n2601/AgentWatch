import assert from "node:assert/strict";
import test from "node:test";
import { createAdminActions } from "../lib/admin-actions-core";
import type { IdentityApi } from "../lib/identity-api";
import { WorkerUnavailableError, type Session } from "../lib/session-core";

const ENTERPRISE_ID = "44444444-4444-4444-8444-444444444444";
const USER_ID = "11111111-1111-4111-8111-111111111111";
const KEY_ID = "22222222-2222-4222-8222-222222222222";
const SECRET = "awi_SECRET_TOKEN_value-1";
const ORIGIN = "https://agentwatch.example.com";

function sessionFor(role: Session["user"]["role"]): Session {
  return {
    token: "session-token",
    user: {
      user_id: "99999999-9999-4999-8999-999999999999",
      email: "operator@example.test",
      role,
      status: "active",
    },
    enterprise: null,
  };
}

const enterprise = (status: "active" | "suspended") => ({
  enterprise_id: ENTERPRISE_ID,
  name: "Acme",
  slug: "acme",
  status,
  created_at: "2026-12-01T09:30:00Z",
});
const adminUser = (status: "active" | "deactivated") => ({
  user_id: USER_ID,
  email: "person@example.test",
  role: "enterprise_member" as const,
  status,
  enterprise_id: ENTERPRISE_ID,
  created_at: "2026-12-01T09:30:00Z",
});
const keyOut = {
  key_id: KEY_ID,
  enterprise_id: ENTERPRISE_ID,
  name: "ci",
  visible_prefix: "awk_live_0123",
  created_by: null,
  created_at: "2026-12-01T09:30:00Z",
  last_used_at: null,
  revoked_at: "2026-12-02T10:00:00Z",
};
const grant = {
  token: SECRET,
  email: "person@example.test",
  expires_at: "2026-12-09T10:00:00Z",
};

type Identity = Pick<
  IdentityApi,
  | "createEnterprise"
  | "putEnterpriseProfile"
  | "setEnterpriseStatus"
  | "setUserStatus"
  | "revokeUserSessions"
  | "createPasswordReset"
  | "createInvite"
  | "revokeAnyKey"
>;
type Failure = { ok: false; kind: string; message: string };

function harness({
  session = sessionFor("platform_admin"),
  identity = {},
  requireSession,
  origin = { ok: true as const, origin: ORIGIN },
}: {
  session?: Session;
  identity?: Partial<Record<keyof Identity, unknown>>;
  requireSession?: () => Promise<Session>;
  origin?: { ok: true; origin: string } | { ok: false; message: string };
} = {}) {
  const calls: { method: string; args: unknown[] }[] = [];
  const refreshes: string[] = [];
  const record =
    (method: string, value: unknown) =>
    async (...args: unknown[]) => {
      calls.push({ method, args });
      return value;
    };
  const api = {
    createEnterprise: record("createEnterprise", {
      ok: true,
      data: enterprise("active"),
    }),
    putEnterpriseProfile: record("putEnterpriseProfile", {
      ok: true,
      data: { profile: EMPTY_PROFILE },
    }),
    setEnterpriseStatus: record("setEnterpriseStatus", {
      ok: true,
      data: enterprise("suspended"),
    }),
    setUserStatus: record("setUserStatus", {
      ok: true,
      data: { ...adminUser("deactivated"), keys_revoked: 0 },
    }),
    revokeUserSessions: record("revokeUserSessions", {
      ok: true,
      data: { ...adminUser("active"), sessions_revoked: 2 },
    }),
    createPasswordReset: record("createPasswordReset", {
      ok: true,
      data: grant,
    }),
    createInvite: record("createInvite", { ok: true, data: grant }),
    revokeAnyKey: record("revokeAnyKey", { ok: true, data: keyOut }),
    ...Object.fromEntries(
      Object.entries(identity).map(([name, value]) => [
        name,
        typeof value === "function" ? value : record(name, value),
      ]),
    ),
  } as unknown as Identity;
  const actions = createAdminActions({
    identity: api,
    requireSession: requireSession ?? (async () => session),
    refresh: () => refreshes.push("refresh"),
    linkOrigin: async () => origin,
  });
  return { actions, calls, refreshes };
}

const failure = (kind: string, message: string): Failure => ({
  ok: false,
  kind,
  message,
});
const form = (fields: Record<string, string>) => {
  const data = new FormData();
  for (const [key, value] of Object.entries(fields)) data.set(key, value);
  return data;
};
const IDLE = { status: "idle" } as const;

/** What the new-enterprise flow sends: a name, a slug, the profile object and who to invite. */
const EMPTY_PROFILE = {
  company: {},
  people: {},
  infrastructure: { providers: [], regions: [], clusters: [] },
  workloads: { frameworks: [], kinds: [], models_served: [] },
  limits: {},
};
const newEnterprise = (
  overrides: Partial<{
    name: string;
    slug: string;
    profile: unknown;
    invitees: string[];
  }> = {},
) => ({
  name: "Acme",
  slug: "acme",
  profile: EMPTY_PROFILE,
  invitees: [] as string[],
  ...overrides,
});

/** Every action, called with valid arguments. */
function everyAction(actions: ReturnType<typeof harness>["actions"]) {
  return {
    createEnterpriseWithProfile: () =>
      actions.createEnterpriseWithProfile(newEnterprise()),
    saveEnterpriseProfile: () =>
      actions.saveEnterpriseProfile(ENTERPRISE_ID, EMPTY_PROFILE, null),
    setEnterpriseStatus: () =>
      actions.setEnterpriseStatus(ENTERPRISE_ID, "suspended"),
    setUserStatus: () => actions.setUserStatus(USER_ID, "deactivated"),
    revokeUserSessions: () => actions.revokeUserSessions(USER_ID),
    createPasswordReset: () => actions.createPasswordReset(USER_ID),
    createInvite: () =>
      actions.createInvite(
        ENTERPRISE_ID,
        IDLE,
        form({ email: "new@example.test" }),
      ),
    revokeKey: () => actions.revokeKey(KEY_ID),
  };
}

test("every action refuses a member session before any worker call", async () => {
  const { actions, calls, refreshes } = harness({
    session: sessionFor("enterprise_member"),
  });
  for (const [name, run] of Object.entries(everyAction(actions))) {
    const result = await run();
    assert.equal(result.status, "error", name);
    assert.match(result.message ?? "", /platform admin/i, name);
  }
  assert.deepEqual(calls, []);
  assert.deepEqual(refreshes, []);
});

test("every action starts with the session guard, and a guard that throws stops it", async () => {
  const order: string[] = [];
  const probe = harness({
    requireSession: async () => {
      order.push("guard");
      return sessionFor("platform_admin");
    },
  });
  await probe.actions.revokeKey(KEY_ID);
  assert.equal(order[0], "guard");

  const signedOut = new Error("NEXT_REDIRECT");
  const { actions, calls } = harness({
    requireSession: async () => {
      throw signedOut;
    },
  });
  for (const run of Object.values(everyAction(actions)))
    await assert.rejects(run(), signedOut);
  assert.deepEqual(calls, []);
});

test("a worker outage while checking the session is reported, with no worker call", async () => {
  const { actions, calls } = harness({
    requireSession: async () => {
      throw new WorkerUnavailableError("down");
    },
  });
  for (const [name, run] of Object.entries(everyAction(actions))) {
    const result = await run();
    assert.equal(result.status, "error", name);
    assert.match(result.message ?? "", /unavailable/i, name);
  }
  assert.deepEqual(calls, []);
});

test("create enterprise validates name, slug, profile and invitees before calling the worker", async () => {
  const { actions, calls } = harness();
  for (const [overrides, field] of [
    [{ name: "" }, "name"],
    [{ name: "   " }, "name"],
    [{ name: "x".repeat(81) }, "name"],
    [{ slug: "" }, "slug"],
    [{ slug: "a" }, "slug"],
    [{ slug: "-acme" }, "slug"],
    [{ slug: "Acme Corp" }, "slug"],
    [{ slug: "acme_corp" }, "slug"],
    [{ slug: `a${"b".repeat(39)}` }, "slug"],
    [{ profile: { company: { surprise: 1 } } }, "profile"],
    [{ profile: null }, "profile"],
    [{ invitees: ["not-an-email"] }, "invitees"],
    [
      {
        invitees: Array.from({ length: 26 }, (_, i) => `p${i}@example.test`),
      },
      "invitees",
    ],
  ] as const) {
    const result = await actions.createEnterpriseWithProfile(
      newEnterprise(overrides as Parameters<typeof newEnterprise>[0]),
    );
    assert.equal(result.status, "error", JSON.stringify(overrides));
    if (result.status === "error") assert.equal(result.field, field);
  }
  assert.deepEqual(calls, []);
});

test("create enterprise trims, lowercases the slug, sends the profile and refreshes", async () => {
  const { actions, calls, refreshes } = harness();
  const profile = {
    ...EMPTY_PROFILE,
    infrastructure: {
      providers: [],
      regions: [],
      clusters: [{ name: "train-a", node_count: 4, gpus_per_node: 8 }],
    },
  };
  const result = await actions.createEnterpriseWithProfile(
    newEnterprise({ name: "  Acme  ", slug: " Acme-1 ", profile }),
  );
  assert.equal(result.status, "ok");
  if (result.status === "ok") {
    assert.equal(result.enterpriseId, ENTERPRISE_ID);
    assert.deepEqual(result.invites, []);
  }
  assert.deepEqual(calls, [
    {
      method: "createEnterprise",
      args: [{ name: "Acme", slug: "acme-1", profile }],
    },
  ]);
  assert.equal(refreshes.length, 1);
});

test("each invitee is invited after the enterprise exists, and one failure does not undo the rest", async () => {
  let attempt = 0;
  const { actions, calls } = harness({
    identity: {
      createInvite: async (body: { email: string }) => {
        attempt += 1;
        return attempt === 2
          ? failure("conflict", "A user with this email already exists")
          : { ok: true, data: { ...grant, email: body.email } };
      },
    },
  });
  const result = await actions.createEnterpriseWithProfile(
    newEnterprise({
      invitees: ["a@example.test", "b@example.test", " a@example.test "],
    }),
  );
  assert.equal(result.status, "ok");
  if (result.status !== "ok") return;
  // The repeated address is invited once.
  assert.deepEqual(
    result.invites.map((invite) => [invite.email, invite.status]),
    [
      ["a@example.test", "ok"],
      ["b@example.test", "error"],
    ],
  );
  const ok = result.invites[0];
  assert.ok(ok.status === "ok" && ok.link.startsWith(ORIGIN));
  assert.match(
    result.invites[1].status === "error" ? result.invites[1].message : "",
    /already exists/,
  );
  assert.deepEqual(
    calls.map((call) => call.method),
    ["createEnterprise"],
  );
});

test("when the link origin cannot be trusted nothing is created", async () => {
  const { actions, calls, refreshes } = harness({
    origin: { ok: false, message: "Set the public address first." },
  });
  const result = await actions.createEnterpriseWithProfile(
    newEnterprise({ invitees: ["a@example.test"] }),
  );
  assert.equal(result.status, "error");
  assert.deepEqual(calls, []);
  assert.deepEqual(refreshes, []);
});

test("enterprise name and invite email limits count code points, as the worker does", async () => {
  // Each emoji is one code point but two UTF-16 code units.
  const emoji = (count: number) => "\u{1F3E2}".repeat(count);
  const { actions, calls } = harness();
  const fits = await actions.createEnterpriseWithProfile(
    newEnterprise({ name: emoji(80) }),
  );
  assert.equal(fits.status, "ok");
  const over = await actions.createEnterpriseWithProfile(
    newEnterprise({ name: emoji(81) }),
  );
  assert.equal(over.status === "error" && over.field, "name");

  // 203 code points (403 code units) is within the 254 characters the worker accepts.
  const email = `${emoji(1)}@${emoji(200)}x`;
  const invite = await actions.createInvite(
    ENTERPRISE_ID,
    IDLE,
    form({ email }),
  );
  assert.equal(invite.status, "ok");
  // Two code points is under the minimum of 3, although it is 4 code units.
  const tiny = await actions.createInvite(
    ENTERPRISE_ID,
    IDLE,
    form({ email: emoji(2) }),
  );
  assert.equal(tiny.status === "error" && tiny.field, "email");
  assert.deepEqual(
    calls.map((call) => call.method),
    ["createEnterprise", "createInvite"],
  );
});

test("create enterprise reports a taken slug against the slug and creates no invitations", async () => {
  const { actions, calls, refreshes } = harness({
    identity: {
      createEnterprise: failure("conflict", "slug already exists"),
    },
  });
  const result = await actions.createEnterpriseWithProfile(
    newEnterprise({ invitees: ["a@example.test"] }),
  );
  assert.equal(result.status, "error");
  if (result.status === "error") {
    assert.equal(result.message, "slug already exists");
    assert.equal(result.field, "slug");
  }
  // Only the failed creation was tried: no invitation followed it.
  assert.deepEqual(
    calls.map((call) => call.method),
    ["createEnterprise"],
  );
  assert.deepEqual(refreshes, []);
});

test("suspend then reactivate round-trips the status through the worker", async () => {
  const { actions, calls, refreshes } = harness();
  const suspended = await actions.setEnterpriseStatus(
    ENTERPRISE_ID,
    "suspended",
  );
  const active = await actions.setEnterpriseStatus(ENTERPRISE_ID, "active");
  assert.equal(suspended.status, "ok");
  assert.match(suspended.message ?? "", /suspended/i);
  assert.equal(active.status, "ok");
  assert.match(active.message ?? "", /active|reactivated/i);
  assert.deepEqual(
    calls.map(({ method, args }) => [method, ...args]),
    [
      ["setEnterpriseStatus", ENTERPRISE_ID, "suspended"],
      ["setEnterpriseStatus", ENTERPRISE_ID, "active"],
    ],
  );
  assert.equal(refreshes.length, 2);
});

test("status and id arguments from the client are validated before any call", async () => {
  const { actions, calls } = harness();
  const bad = [
    await actions.setEnterpriseStatus(ENTERPRISE_ID, "deleted" as never),
    await actions.setEnterpriseStatus("not-a-uuid", "active"),
    await actions.setUserStatus(USER_ID, "suspended" as never),
    await actions.setUserStatus("../admin", "active"),
    await actions.setUserStatus(USER_ID, "active", true),
    await actions.setUserStatus(USER_ID, "deactivated", "yes" as never),
    await actions.revokeUserSessions("../admin"),
    await actions.createPasswordReset("x"),
    await actions.revokeKey("1; DROP"),
    await actions.createInvite("x", IDLE, form({ email: "a@b.test" })),
  ];
  for (const result of bad) assert.equal(result.status, "error");
  assert.deepEqual(calls, []);
});

test("deactivating yourself surfaces the worker's 409 text and does not refresh", async () => {
  const text = "You cannot deactivate your own account.";
  const { actions, refreshes } = harness({
    identity: { setUserStatus: failure("conflict", text) },
  });
  const result = await actions.setUserStatus(USER_ID, "deactivated");
  assert.deepEqual(result, { status: "error", message: text });
  assert.deepEqual(refreshes, []);
});

test("user status, key revoke and enterprise status map worker failures to wording", async () => {
  const cases: [string, RegExp][] = [
    ["unauthenticated", /session has expired/i],
    ["forbidden", /cannot do that/i],
    ["not_found", /no longer exists|not found/i],
    ["rate_limited", /too many/i],
    ["unavailable", /unavailable/i],
    ["invalid_response", /unavailable/i],
  ];
  for (const [kind, pattern] of cases) {
    const { actions } = harness({
      identity: {
        revokeAnyKey: failure(kind, "worker text"),
        setUserStatus: failure(kind, "worker text"),
        setEnterpriseStatus: failure(kind, "worker text"),
      },
    });
    for (const result of [
      await actions.revokeKey(KEY_ID),
      await actions.setUserStatus(USER_ID, "active"),
      await actions.setEnterpriseStatus(ENTERPRISE_ID, "active"),
    ]) {
      assert.equal(result.status, "error", kind);
      assert.match(result.message ?? "", pattern, kind);
      assert.doesNotMatch(result.message ?? "", /worker text/);
    }
  }
});

test("revoking a key reports success and refreshes; a missing key refreshes too", async () => {
  const ok = harness();
  const revoked = await ok.actions.revokeKey(KEY_ID);
  assert.equal(revoked.status, "ok");
  assert.deepEqual(ok.calls, [{ method: "revokeAnyKey", args: [KEY_ID] }]);
  assert.equal(ok.refreshes.length, 1);

  const gone = harness({
    identity: { revokeAnyKey: failure("not_found", "no such key") },
  });
  const result = await gone.actions.revokeKey(KEY_ID);
  assert.equal(result.status, "error");
  assert.equal(gone.refreshes.length, 1);
});

test("the invite link is built on the trusted origin, never on client input", async () => {
  const { actions, calls } = harness();
  const result = await actions.createInvite(
    ENTERPRISE_ID,
    IDLE,
    form({
      email: " New@Example.test ",
      origin: "https://evil.example",
      host: "evil.example",
      role: "platform_admin",
      enterprise_id: "00000000-0000-4000-8000-000000000000",
    }),
  );
  assert.equal(result.status, "ok");
  if (result.status !== "ok") return;
  assert.equal(
    result.link,
    `${ORIGIN}/accept-invite?token=${encodeURIComponent(SECRET)}`,
  );
  assert.equal(result.expiresAt, grant.expires_at);
  assert.equal(result.email, grant.email);
  // The enterprise comes from the page and the role is always member, whatever the form says.
  assert.deepEqual(calls, [
    {
      method: "createInvite",
      args: [
        {
          email: "New@Example.test",
          role: "enterprise_member",
          enterprise_id: ENTERPRISE_ID,
        },
      ],
    },
  ]);
});

test("without a trusted origin the invite and the reset fail closed before any worker call", async () => {
  const message =
    "Set AGENTWATCH_WEB_PUBLIC_URL on the web server. Nothing was created.";
  const { actions, calls } = harness({ origin: { ok: false, message } });
  const invite = await actions.createInvite(
    ENTERPRISE_ID,
    IDLE,
    form({ email: "new@example.test" }),
  );
  const reset = await actions.createPasswordReset(USER_ID);
  for (const result of [invite, reset]) {
    assert.equal(result.status, "error");
    assert.equal(result.message, message);
    assert.equal("link" in result, false);
  }
  assert.deepEqual(calls, []);
});

test("invite validates the email and keeps it on a worker rejection", async () => {
  const { actions, calls } = harness();
  for (const email of [
    "",
    "   ",
    "nobody",
    "a@",
    "@b.test",
    "a b@c.test",
    `${"x".repeat(250)}@b.test`,
  ]) {
    const result = await actions.createInvite(
      ENTERPRISE_ID,
      IDLE,
      form({ email }),
    );
    assert.equal(result.status, "error", email);
    if (result.status === "error") assert.equal(result.field, "email");
  }
  assert.deepEqual(calls, []);

  const conflict = harness({
    identity: {
      createInvite: failure("conflict", "That email already has an account."),
    },
  });
  const result = await conflict.actions.createInvite(
    ENTERPRISE_ID,
    IDLE,
    form({ email: "dup@example.test" }),
  );
  assert.equal(result.status, "error");
  if (result.status === "error") {
    assert.equal(result.message, "That email already has an account.");
    assert.equal(result.email, "dup@example.test");
  }
});

test("a password reset returns its link once and does not put the token in any message", async () => {
  const { actions, calls } = harness();
  const result = await actions.createPasswordReset(USER_ID);
  assert.equal(result.status, "ok");
  if (result.status !== "ok") return;
  assert.equal(
    result.link,
    `${ORIGIN}/reset-password?token=${encodeURIComponent(SECRET)}`,
  );
  assert.equal(result.expiresAt, grant.expires_at);
  assert.equal(result.email, grant.email);
  assert.deepEqual(calls, [{ method: "createPasswordReset", args: [USER_ID] }]);
  assert.equal((result.message ?? "").includes(SECRET), false);
});

test("a failed invite or reset never carries a token", async () => {
  const { actions } = harness({
    identity: {
      createInvite: failure("invalid_request", "email: invalid"),
      createPasswordReset: failure("conflict", "The user is deactivated."),
    },
  });
  const invite = await actions.createInvite(
    ENTERPRISE_ID,
    IDLE,
    form({ email: "a@b.test" }),
  );
  const reset = await actions.createPasswordReset(USER_ID);
  assert.equal(invite.status, "error");
  assert.equal(reset.status, "error");
  assert.equal(reset.message, "The user is deactivated.");
  assert.equal(JSON.stringify([invite, reset]).includes(SECRET), false);
});

test("deactivating with revokeKeys asks the worker to revoke and says how many keys stopped", async () => {
  const { actions, calls, refreshes } = harness({
    identity: {
      setUserStatus: {
        ok: true,
        data: { ...adminUser("deactivated"), keys_revoked: 2 },
      },
    },
  });
  const result = await actions.setUserStatus(USER_ID, "deactivated", true);
  assert.deepEqual(calls, [
    {
      method: "setUserStatus",
      args: [USER_ID, "deactivated", { revokeKeys: true }],
    },
  ]);
  assert.equal(result.status, "ok");
  assert.match(result.message, /deactivated and signed out/);
  assert.match(result.message, /2 SDK keys they created were revoked/);
  assert.equal(refreshes.length, 1);

  const one = harness({
    identity: {
      setUserStatus: {
        ok: true,
        data: { ...adminUser("deactivated"), keys_revoked: 1 },
      },
    },
  });
  const single = await one.actions.setUserStatus(USER_ID, "deactivated", true);
  assert.match(single.message, /1 SDK key they created was revoked/);
});

test("deactivating without revokeKeys says the keys still work", async () => {
  const { actions, calls } = harness();
  const result = await actions.setUserStatus(USER_ID, "deactivated");
  assert.deepEqual(calls[0]?.args, [
    USER_ID,
    "deactivated",
    { revokeKeys: false },
  ]);
  assert.match(result.message, /SDK keys they created still work/);
});

test("signing a user out everywhere reports the sessions ended and keeps the page as is", async () => {
  const { actions, calls, refreshes } = harness();
  const result = await actions.revokeUserSessions(USER_ID);
  assert.deepEqual(calls, [{ method: "revokeUserSessions", args: [USER_ID] }]);
  assert.equal(result.status, "ok");
  assert.match(result.message, /signed out everywhere \(2 sessions ended\)/);
  assert.match(result.message, /current password still signs in/);
  assert.deepEqual(refreshes, []);

  const failed = harness({
    identity: { revokeUserSessions: failure("not_found", "Not found") },
  });
  const missing = await failed.actions.revokeUserSessions(USER_ID);
  assert.equal(missing.status, "error");
  assert.match(missing.message, /no longer exists/);
});

test("saving a profile sends the validated profile with the time it was read, then refreshes", async () => {
  const { actions, calls, refreshes } = harness();
  const result = await actions.saveEnterpriseProfile(
    ENTERPRISE_ID,
    EMPTY_PROFILE,
    "2026-12-05T08:00:00Z",
  );
  assert.equal(result.status, "ok");
  assert.deepEqual(calls[0], {
    method: "putEnterpriseProfile",
    args: [ENTERPRISE_ID, EMPTY_PROFILE, "2026-12-05T08:00:00Z"],
  });
  assert.equal(refreshes.length, 1);
});

test("a profile that fails validation, a bad id or a bad timestamp never reaches the worker", async () => {
  const { actions, calls, refreshes } = harness();
  const invalid = await actions.saveEnterpriseProfile(
    ENTERPRISE_ID,
    { ...EMPTY_PROFILE, limits: { max_active_keys: 0 } },
    null,
  );
  assert.equal(invalid.status, "error");
  const badId = await actions.saveEnterpriseProfile(
    "nope",
    EMPTY_PROFILE,
    null,
  );
  assert.equal(badId.status, "error");
  const badStamp = await actions.saveEnterpriseProfile(
    ENTERPRISE_ID,
    EMPTY_PROFILE,
    "yesterday",
  );
  assert.equal(badStamp.status, "error");
  assert.deepEqual(calls, []);
  assert.deepEqual(refreshes, []);
});

test("saving over a newer profile says so and does not refresh, and other failures use the usual wording", async () => {
  const stale = harness({
    identity: {
      putEnterpriseProfile: failure("conflict", "profile was changed"),
    },
  });
  const conflict = await stale.actions.saveEnterpriseProfile(
    ENTERPRISE_ID,
    EMPTY_PROFILE,
    "2026-12-05T08:00:00Z",
  );
  assert.equal(conflict.status, "error");
  assert.match(
    conflict.message,
    /Someone saved this profile after you opened it/,
  );
  assert.deepEqual(stale.refreshes, []);
  const down = harness({
    identity: { putEnterpriseProfile: failure("unavailable", "x") },
  });
  const outage = await down.actions.saveEnterpriseProfile(
    ENTERPRISE_ID,
    EMPTY_PROFILE,
    null,
  );
  assert.match(outage.message, /unavailable right now/);
});
