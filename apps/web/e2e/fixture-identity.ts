// Scripted `/v1/auth/*`, `/v1/admin/*` and `/v1/enterprise/*` routes for the sign-in and admin
// browser tests (e2e/auth.spec.ts, admin.spec.ts, auth-layout.spec.ts). It follows the response
// shapes of api/openapi/identity.json, with the worker's status codes for the cases the pages
// handle, and keeps all state in memory. Every account, password and token here is synthetic and
// obviously fake (`aw_sess_TEST_*`, `aw_invite_TEST_*`, `aw_live_TEST_*`); none is a real
// secret. Behaviour it does not script (rate limits) answers 404. The admin analyses answer
// synthetic payloads from e2e/fixtures/admin-analysis.ts, switchable to empty or unavailable.

import {
  customerHealthWithoutRunTimes,
  emptyCustomerHealth,
  emptyServerLoad,
  scriptedCustomerHealth,
  scriptedServerLoad,
} from "./fixtures/admin-analysis";
import {
  enterpriseProfileSchema,
  profileTotals,
  type Cluster,
} from "../lib/enterprise-profile";

type JsonObject = Record<string, unknown>;
type Respond = (status: number, body?: unknown) => void;

type Enterprise = {
  enterprise_id: string;
  name: string;
  slug: string;
  status: "active" | "suspended";
  created_at: string;
};
type User = {
  user_id: string;
  email: string;
  role: "platform_admin" | "enterprise_member";
  status: "active" | "deactivated";
  enterprise_id: string | null;
  password: string;
  created_at: string;
};
type Session = { user_id: string; expiresAtMs: number; expired: boolean };
type Invite = {
  email: string;
  enterprise_id: string;
  expires_at: string;
  used: boolean;
};
type Reset = { user_id: string; expires_at: string; used: boolean };
type Key = {
  key_id: string;
  enterprise_id: string;
  name: string;
  visible_prefix: string;
  created_by: string | null;
  created_at: string;
  last_used_at: string | null;
  revoked_at: string | null;
};
type AuditEvent = {
  event_id: number;
  at: string;
  actor_user_id: string | null;
  enterprise_id: string | null;
  action: string;
  target: string | null;
  detail: JsonObject;
};
type Principal = { session: Session; user: User };
/** What `/v1/admin/analysis/*` answers: scripted data, empty history, a 503, or scripted
 * data whose run times the worker could not read in time. */
export type AnalysisMode = "scripted" | "empty" | "down" | "no-run-times";
const ANALYSIS_MODES: readonly AnalysisMode[] = [
  "scripted",
  "empty",
  "down",
  "no-run-times",
];
const isAnalysisMode = (value: unknown): value is AnalysisMode =>
  ANALYSIS_MODES.some((mode) => mode === value);
const SERVER_LOAD_DEFAULT_DAYS = 90;
const SERVER_LOAD_MAX_DAYS = 366;

export const SEEDED_ADMIN = {
  email: "admin@agentwatch.test",
  password: "admin-password-TEST-1",
} as const;
export const SEEDED_ENTERPRISE = {
  enterpriseId: "00000000-0000-4000-8000-000200000001",
  name: "Acme Research",
  slug: "acme-research",
} as const;

const SESSION_LIFETIME_MS = 60 * 60 * 1000;
/**
 * Local demos only (`FIXTURE_DEV_SESSION=1`, never set by the tests): the seeded admin always
 * gets one fixed session token that lasts 30 days and is present again after the fixture
 * restarts, so a browser that signed in once stays signed in. The token is synthetic.
 */
const DEV_SESSION = process.env.FIXTURE_DEV_SESSION === "1";
const DEV_ADMIN_TOKEN = "aw_sess_TEST_DEV_ADMIN";
/** The demo's enterprise member, in Acme Research, with a fixed session of its own. */
export const DEV_MEMBER = {
  email: "demo.member@acme.test",
  password: "member-password-TEST-1",
  token: "aw_sess_TEST_DEV_MEMBER",
} as const;
const DEV_SESSION_LIFETIME_MS = 30 * 24 * 60 * 60 * 1000;
const INVITE_LIFETIME_MS = 7 * 24 * 60 * 60 * 1000;
const AUDIT_DEFAULT_LIMIT = 50;
const KEY_PREFIX_LENGTH = 16;

/** `00000000-0000-4000-8000-<kind><number>`: deterministic and valid as a UUID. */
function fixtureId(kind: "user" | "enterprise" | "key", n: number) {
  const prefix = { user: "0001", enterprise: "0002", key: "0003" }[kind];
  return `00000000-0000-4000-8000-${prefix}${String(n).padStart(8, "0")}`;
}

const isoNow = () => new Date().toISOString();
const bearerOf = (authorization: string | undefined) =>
  authorization?.match(/^Bearer (.+)$/)?.[1] ?? null;
const isObject = (value: unknown): value is JsonObject =>
  typeof value === "object" && value !== null && !Array.isArray(value);
const text = (body: unknown, field: string) =>
  isObject(body) && typeof body[field] === "string"
    ? (body[field] as string)
    : null;

export function createIdentityFixture() {
  let users = new Map<string, User>();
  let enterprises = new Map<string, Enterprise>();
  /** The declared profiles by enterprise, as the worker's `enterprise_profiles` table holds them. */
  let profiles = new Map<string, { profile: JsonObject; updated_at: string }>();
  let lastStampMs = 0;
  /** An `updated_at` that always moves forward, so two quick saves never share a stamp. */
  const profileStamp = () => {
    lastStampMs = Math.max(lastStampMs + 1, Date.now());
    return new Date(lastStampMs).toISOString();
  };
  let sessions = new Map<string, Session>();
  let invites = new Map<string, Invite>();
  let resets = new Map<string, Reset>();
  let keys = new Map<string, Key>();
  let audit: AuditEvent[] = [];
  let runEnterprise = new Map<string, string>();
  let analysisMode: AnalysisMode = "scripted";
  /**
   * A `409` detail the next member key creation answers with, as the worker does when the
   * creator is deactivated or the enterprise suspended while the request is in flight.
   */
  let nextKeyRefusal: string | null = null;
  let counters = {
    user: 0,
    enterprise: 0,
    key: 0,
    session: 0,
    invite: 0,
    reset: 0,
  };

  function record(
    actor: User | null,
    action: string,
    {
      enterpriseId = null,
      target = null,
      detail = {},
    }: {
      enterpriseId?: string | null;
      target?: string | null;
      detail?: JsonObject;
    } = {},
  ) {
    audit.push({
      event_id: audit.length + 1,
      at: isoNow(),
      actor_user_id: actor?.user_id ?? null,
      enterprise_id: enterpriseId,
      action,
      target,
      detail,
    });
  }

  function addEnterprise(name: string, slug: string): Enterprise {
    counters.enterprise += 1;
    const enterprise: Enterprise = {
      enterprise_id:
        counters.enterprise === 1
          ? SEEDED_ENTERPRISE.enterpriseId
          : fixtureId("enterprise", counters.enterprise),
      name,
      slug,
      status: "active",
      created_at: isoNow(),
    };
    enterprises.set(enterprise.enterprise_id, enterprise);
    return enterprise;
  }

  function addUser(
    email: string,
    password: string,
    role: User["role"],
    enterpriseId: string | null,
  ): User {
    counters.user += 1;
    const user: User = {
      user_id: fixtureId("user", counters.user),
      email,
      role,
      status: "active",
      enterprise_id: enterpriseId,
      password,
      created_at: isoNow(),
    };
    users.set(user.user_id, user);
    return user;
  }

  /** The seeded state every test starts from: one admin and one active enterprise. */
  function reset() {
    users = new Map();
    enterprises = new Map();
    profiles = new Map();
    sessions = new Map();
    invites = new Map();
    resets = new Map();
    keys = new Map();
    audit = [];
    runEnterprise = new Map();
    analysisMode = "scripted";
    nextKeyRefusal = null;
    counters = {
      user: 0,
      enterprise: 0,
      key: 0,
      session: 0,
      invite: 0,
      reset: 0,
    };
    const admin = addUser(
      SEEDED_ADMIN.email,
      SEEDED_ADMIN.password,
      "platform_admin",
      null,
    );
    const acme = addEnterprise(SEEDED_ENTERPRISE.name, SEEDED_ENTERPRISE.slug);
    if (DEV_SESSION) {
      sessions.set(DEV_ADMIN_TOKEN, {
        user_id: admin.user_id,
        expiresAtMs: Date.now() + DEV_SESSION_LIFETIME_MS,
        expired: false,
      });
      const member = addUser(
        DEV_MEMBER.email,
        DEV_MEMBER.password,
        "enterprise_member",
        acme.enterprise_id,
      );
      sessions.set(DEV_MEMBER.token, {
        user_id: member.user_id,
        expiresAtMs: Date.now() + DEV_SESSION_LIFETIME_MS,
        expired: false,
      });
    }
  }
  reset();

  const userView = (user: User) => ({
    user_id: user.user_id,
    email: user.email,
    role: user.role,
    status: user.status,
  });
  const adminUserView = (user: User) => ({
    ...userView(user),
    enterprise_id: user.enterprise_id,
    created_at: user.created_at,
  });
  const keyView = ({ ...key }: Key) => key;

  function newSession(user: User) {
    const fixedAdmin =
      DEV_SESSION &&
      user.email === SEEDED_ADMIN.email &&
      user.role === "platform_admin";
    counters.session += 1;
    const token = fixedAdmin
      ? DEV_ADMIN_TOKEN
      : `aw_sess_TEST_${String(counters.session).padStart(4, "0")}`;
    const expiresAtMs =
      Date.now() +
      (DEV_SESSION ? DEV_SESSION_LIFETIME_MS : SESSION_LIFETIME_MS);
    sessions.set(token, { user_id: user.user_id, expiresAtMs, expired: false });
    return {
      session_token: token,
      expires_at: new Date(expiresAtMs).toISOString(),
      user: userView(user),
    };
  }

  const memberEnterprise = (user: User) =>
    user.enterprise_id ? (enterprises.get(user.enterprise_id) ?? null) : null;
  /** The worker refuses a deactivated user and a member of a suspended enterprise. */
  const mayAct = (user: User) =>
    user.status === "active" &&
    (user.role === "platform_admin" ||
      memberEnterprise(user)?.status === "active");

  function principalOf(authorization: string | undefined) {
    const token = bearerOf(authorization);
    const session = token ? sessions.get(token) : undefined;
    if (!session || session.expired || session.expiresAtMs <= Date.now())
      return { kind: "unauthenticated" as const };
    const user = users.get(session.user_id);
    if (!user) return { kind: "unauthenticated" as const };
    if (!mayAct(user)) return { kind: "suspended" as const };
    return { kind: "ok" as const, principal: { session, user } };
  }

  /** The caller, or the response the worker would give instead. */
  function requireRole(
    authorization: string | undefined,
    role: User["role"],
    respond: Respond,
  ): Principal | null {
    const found = principalOf(authorization);
    if (found.kind === "unauthenticated") {
      respond(401, { detail: "Not authenticated" });
      return null;
    }
    if (found.kind === "suspended") {
      respond(403, { detail: "This account is suspended" });
      return null;
    }
    if (found.principal.user.role !== role) {
      respond(403, { detail: "Not allowed for this account" });
      return null;
    }
    return found.principal;
  }

  /** The declared clusters of a stored profile, or null when it declares none. */
  function declaredClusters(
    stored: { profile: JsonObject } | undefined,
  ): JsonObject[] | null {
    const infrastructure = stored?.profile.infrastructure;
    const clusters = isObject(infrastructure) ? infrastructure.clusters : null;
    return Array.isArray(clusters) && clusters.length > 0
      ? (clusters as JsonObject[])
      : null;
  }

  /** Unset optional fields the way the worker sends them: present, as null. */
  const NULLABLE_FIELDS: Record<string, string[]> = {
    company: [
      "legal_name",
      "industry",
      "size_band",
      "website",
      "country",
      "time_zone",
      "tier",
      "contract_start",
    ],
    people: [
      "primary_admin",
      "technical_owner",
      "billing_contact",
      "escalation",
    ],
    infrastructure: ["deployment_model", "orchestrator"],
    workloads: ["expected_runs_per_day", "peak_concurrent_runs"],
    limits: [
      "max_active_keys",
      "data_retention_days",
      "default_sampling_interval_seconds",
      "run_quota_per_day",
      "gpu_hour_budget_per_month",
      "data_residency_region",
      "sso_required",
    ],
  };
  function profileOut(enterpriseId: string) {
    const stored = profiles.get(enterpriseId);
    if (!stored)
      return {
        enterprise_id: enterpriseId,
        schema_version: null,
        profile: null,
        totals: null,
        updated_at: null,
      };
    const profile = Object.fromEntries(
      Object.entries(stored.profile).map(([section, value]) => [
        section,
        {
          ...Object.fromEntries(
            (NULLABLE_FIELDS[section] ?? []).map((field) => [field, null]),
          ),
          ...(value as JsonObject),
        },
      ]),
    );
    const clusters = (declaredClusters(stored) ?? []) as unknown as Cluster[];
    return {
      enterprise_id: enterpriseId,
      schema_version: 1,
      profile,
      totals: profileTotals(clusters),
      updated_at: stored.updated_at,
    };
  }

  const enterpriseSummary = (enterprise: Enterprise) => {
    const members = [...users.values()].filter(
      (user) => user.enterprise_id === enterprise.enterprise_id,
    );
    const clusters = declaredClusters(profiles.get(enterprise.enterprise_id));
    return {
      ...enterprise,
      declared_gpu_count:
        clusters === null
          ? null
          : clusters.reduce(
              (sum, c) => sum + Number(c.node_count) * Number(c.gpus_per_node),
              0,
            ),
      declared_node_count:
        clusters === null
          ? null
          : clusters.reduce((sum, c) => sum + Number(c.node_count), 0),
      run_count: [...runEnterprise.values()].filter(
        (id) => id === enterprise.enterprise_id,
      ).length,
      last_run_at: null,
      user_count: members.length,
      active_key_count: [...keys.values()].filter(
        (key) =>
          key.enterprise_id === enterprise.enterprise_id &&
          key.revoked_at === null,
      ).length,
    };
  };

  function auth(
    method: string,
    action: string,
    body: unknown,
    authorization: string | undefined,
    respond: Respond,
  ) {
    if (method === "POST" && action === "login") {
      const email = text(body, "email")?.toLowerCase() ?? "";
      const user = [...users.values()].find((u) => u.email === email);
      // Unknown, wrong password, deactivated and suspended all read the same: a generic 401.
      if (!user || user.password !== text(body, "password") || !mayAct(user)) {
        record(null, "login.failed", { detail: { email } });
        return respond(401, { detail: "Invalid email or password" });
      }
      record(user, "login.succeeded", { enterpriseId: user.enterprise_id });
      return respond(200, newSession(user));
    }
    if (method === "POST" && action === "accept-invite") {
      const token = text(body, "token") ?? "";
      const invite = invites.get(token);
      if (!invite || invite.used || Date.parse(invite.expires_at) <= Date.now())
        return respond(400, { detail: "Invite is invalid or expired" });
      const password = text(body, "password") ?? "";
      if (password.length < 12)
        return respond(422, {
          detail: [
            {
              loc: ["body", "password"],
              msg: "String should have at least 12 characters",
            },
          ],
        });
      invite.used = true;
      const user = addUser(
        invite.email,
        password,
        "enterprise_member",
        invite.enterprise_id,
      );
      record(user, "invite.accepted", {
        enterpriseId: invite.enterprise_id,
        target: invite.email,
      });
      return respond(200, newSession(user));
    }
    if (method === "POST" && action === "reset-password") {
      const reset = resets.get(text(body, "token") ?? "");
      const target = reset ? users.get(reset.user_id) : undefined;
      if (
        !reset ||
        !target ||
        reset.used ||
        Date.parse(reset.expires_at) <= Date.now()
      )
        return respond(400, { detail: "Reset link is invalid or expired" });
      const password = text(body, "password") ?? "";
      if (password.length < 12)
        return respond(422, {
          detail: [
            {
              loc: ["body", "password"],
              msg: "String should have at least 12 characters",
            },
          ],
        });
      reset.used = true;
      target.password = password;
      // A reset ends every session the user had, as the worker does.
      for (const [token, session] of sessions)
        if (session.user_id === target.user_id) sessions.delete(token);
      record(target, "password.reset", { enterpriseId: target.enterprise_id });
      return respond(201, newSession(target));
    }
    if (method === "POST" && action === "change-password") {
      const found = principalOf(authorization);
      if (found.kind === "unauthenticated")
        return respond(401, { detail: "Not authenticated" });
      if (found.kind === "suspended")
        return respond(403, { detail: "Account suspended" });
      const { user } = found.principal;
      const next = text(body, "new_password") ?? "";
      if (next.length < 12)
        return respond(422, {
          detail: [
            {
              loc: ["body", "new_password"],
              msg: "String should have at least 12 characters",
            },
          ],
        });
      if (text(body, "current_password") !== user.password) {
        record(user, "login.failed", {
          enterpriseId: user.enterprise_id,
          detail: { via: "change_password" },
        });
        return respond(400, { detail: "Current password is incorrect" });
      }
      user.password = next;
      // The caller's session stays; every other session of the user ends, as the worker does.
      const current = bearerOf(authorization);
      let ended = 0;
      for (const [token, session] of sessions)
        if (session.user_id === user.user_id && token !== current) {
          sessions.delete(token);
          ended += 1;
        }
      record(user, "password.changed", {
        enterpriseId: user.enterprise_id,
        target: user.user_id,
        detail: { other_sessions_revoked: ended },
      });
      return respond(200, { other_sessions_revoked: ended });
    }
    if (method === "POST" && action === "logout") {
      const token = bearerOf(authorization);
      if (!token || !sessions.has(token))
        return respond(401, { detail: "Not authenticated" });
      sessions.delete(token);
      return respond(204);
    }
    if (method === "GET" && action === "me") {
      const found = principalOf(authorization);
      if (found.kind === "unauthenticated")
        return respond(401, { detail: "Not authenticated" });
      if (found.kind === "suspended")
        return respond(403, { detail: "This account is suspended" });
      const { user } = found.principal;
      const enterprise = memberEnterprise(user);
      return respond(200, {
        user: userView(user),
        enterprise: enterprise && {
          enterprise_id: enterprise.enterprise_id,
          name: enterprise.name,
          status: enterprise.status,
        },
      });
    }
    return respond(404, { detail: "Not found" });
  }

  function analysis(id: string | undefined, url: URL, respond: Respond) {
    if (id !== "customer-health" && id !== "server-load")
      return respond(404, { detail: "Not found" });
    if (analysisMode === "down")
      return respond(503, {
        detail: "The analysis could not be read in time. Try again.",
      });
    const now = new Date();
    if (id === "customer-health")
      return respond(
        200,
        analysisMode === "empty"
          ? emptyCustomerHealth(now)
          : analysisMode === "no-run-times"
            ? customerHealthWithoutRunTimes(now)
            : scriptedCustomerHealth(now),
      );
    const raw = url.searchParams.get("days");
    const days = raw === null ? SERVER_LOAD_DEFAULT_DAYS : Number(raw);
    if (!Number.isInteger(days) || days < 1 || days > SERVER_LOAD_MAX_DAYS)
      return respond(422, { detail: "days must be 1 to 366" });
    return respond(
      200,
      analysisMode === "empty"
        ? emptyServerLoad(now, days)
        : scriptedServerLoad(now, days),
    );
  }

  function admin(
    method: string,
    parts: string[],
    url: URL,
    body: unknown,
    authorization: string | undefined,
    respond: Respond,
  ) {
    const caller = requireRole(authorization, "platform_admin", respond);
    if (!caller) return;
    const actor = caller.user;
    const [resource, id, sub] = parts;

    if (resource === "analysis" && method === "GET" && !sub)
      return analysis(id, url, respond);

    if (resource === "enterprises" && !id) {
      if (method === "GET")
        return respond(200, {
          enterprises: [...enterprises.values()].map(enterpriseSummary),
        });
      if (method === "POST") {
        const name = text(body, "name")?.trim() ?? "";
        const slug = text(body, "slug") ?? "";
        if (!name || !slug)
          return respond(422, { detail: "name and slug are required" });
        if ([...enterprises.values()].some((e) => e.slug === slug))
          return respond(409, {
            detail: "An enterprise with that slug exists",
          });
        const given = isObject(body) ? body.profile : undefined;
        const profile =
          given === undefined || given === null
            ? undefined
            : enterpriseProfileSchema.safeParse(given);
        if (profile && !profile.success)
          return respond(422, { detail: "The profile is not valid" });
        const enterprise = addEnterprise(name, slug);
        if (profile?.success)
          profiles.set(enterprise.enterprise_id, {
            profile: profile.data as JsonObject,
            updated_at: profileStamp(),
          });
        record(actor, "enterprise.created", {
          enterpriseId: enterprise.enterprise_id,
          target: enterprise.enterprise_id,
          detail: { name, slug, with_profile: profile !== undefined },
        });
        return respond(201, enterprise);
      }
    }
    const enterprise =
      resource === "enterprises" && id ? enterprises.get(id) : undefined;
    if (resource === "enterprises" && id) {
      if (!enterprise) return respond(404, { detail: "Not found" });
      if (method === "PATCH" && !sub) {
        const status = text(body, "status");
        if (status !== "active" && status !== "suspended")
          return respond(422, { detail: "status must be active or suspended" });
        enterprise.status = status;
        record(actor, "enterprise.status_changed", {
          enterpriseId: enterprise.enterprise_id,
          target: enterprise.enterprise_id,
          detail: { status },
        });
        return respond(200, enterprise);
      }
      if (sub === "profile" && method === "GET")
        return respond(200, profileOut(enterprise.enterprise_id));
      if (sub === "profile" && method === "PUT") {
        const parsed = isObject(body)
          ? enterpriseProfileSchema.safeParse(body.profile)
          : null;
        if (!parsed?.success)
          return respond(422, { detail: "The profile is not valid" });
        const expected =
          isObject(body) && typeof body.expected_updated_at === "string"
            ? body.expected_updated_at
            : null;
        const current = profiles.get(enterprise.enterprise_id);
        // A caller that read no profile may only create one; otherwise it must hand back the
        // `updated_at` it read, or the edit made in between would be lost.
        if (
          (current === undefined && expected !== null) ||
          (current !== undefined &&
            (expected === null ||
              Date.parse(expected) !== Date.parse(current.updated_at)))
        )
          return respond(409, {
            detail: "The profile changed since it was read",
          });
        const next = parsed.data as JsonObject;
        const sections = Object.keys(next)
          .filter(
            (key) =>
              current === undefined ||
              JSON.stringify(next[key]) !==
                JSON.stringify(current.profile[key]),
          )
          .sort();
        profiles.set(enterprise.enterprise_id, {
          profile: next,
          updated_at: profileStamp(),
        });
        record(
          actor,
          current === undefined
            ? "enterprise.profile_created"
            : "enterprise.profile_updated",
          {
            enterpriseId: enterprise.enterprise_id,
            target: enterprise.enterprise_id,
            detail: { sections },
          },
        );
        return respond(200, profileOut(enterprise.enterprise_id));
      }
      if (method === "GET" && sub === "keys")
        return respond(200, {
          keys: [...keys.values()]
            .filter((key) => key.enterprise_id === id)
            .map(keyView),
        });
    }
    if (resource === "users" && !id && method === "GET") {
      const scope = url.searchParams.get("enterprise");
      return respond(200, {
        users: [...users.values()]
          .filter((user) => scope === null || user.enterprise_id === scope)
          .map(adminUserView),
      });
    }
    if (resource === "users" && id && method === "PATCH") {
      const target = users.get(id);
      if (!target) return respond(404, { detail: "Not found" });
      const status = text(body, "status");
      if (status !== "active" && status !== "deactivated")
        return respond(422, { detail: "status must be active or deactivated" });
      const revokeKeys = isObject(body) && body.revoke_keys === true;
      if (revokeKeys && status !== "deactivated")
        return respond(422, {
          detail: "revoke_keys applies only when deactivating a user",
        });
      if (target.user_id === actor.user_id && status === "deactivated")
        return respond(409, { detail: "You cannot deactivate yourself" });
      target.status = status;
      // The worker revokes the active keys this user created, one audit event each.
      let keysRevoked = 0;
      if (revokeKeys)
        for (const key of keys.values())
          if (key.created_by === target.user_id && key.revoked_at === null) {
            key.revoked_at = isoNow();
            keysRevoked += 1;
            record(actor, "key.revoked", {
              enterpriseId: key.enterprise_id,
              target: key.key_id,
              detail: { name: key.name, reason: "creator_deactivated" },
            });
          }
      record(actor, "user.status_changed", {
        enterpriseId: target.enterprise_id,
        target: target.user_id,
        detail: { status, ...(revokeKeys && { keys_revoked: keysRevoked }) },
      });
      return respond(200, {
        ...adminUserView(target),
        keys_revoked: keysRevoked,
      });
    }
    if (
      resource === "users" &&
      id &&
      sub === "sessions" &&
      parts[3] === "revoke" &&
      method === "POST"
    ) {
      const target = users.get(id);
      if (!target) return respond(404, { detail: "Not found" });
      let ended = 0;
      for (const [token, session] of sessions)
        if (session.user_id === target.user_id) {
          sessions.delete(token);
          ended += 1;
        }
      record(actor, "user.sessions_revoked", {
        enterpriseId: target.enterprise_id,
        target: target.user_id,
        detail: { sessions_revoked: ended },
      });
      return respond(200, {
        ...adminUserView(target),
        sessions_revoked: ended,
      });
    }
    if (
      resource === "users" &&
      id &&
      sub === "password-reset" &&
      method === "POST"
    ) {
      const target = users.get(id);
      if (!target) return respond(404, { detail: "Not found" });
      if (!mayAct(target))
        return respond(409, {
          detail: "The user is deactivated or their enterprise is suspended",
        });
      // A newer reset supersedes an unused older one.
      for (const reset of resets.values())
        if (reset.user_id === id) reset.used = true;
      counters.reset += 1;
      const token = `aw_reset_TEST_${String(counters.reset).padStart(4, "0")}`;
      const expiresAt = new Date(Date.now() + INVITE_LIFETIME_MS).toISOString();
      resets.set(token, { user_id: id, expires_at: expiresAt, used: false });
      record(actor, "password.reset_requested", {
        enterpriseId: target.enterprise_id,
        target: target.user_id,
      });
      return respond(201, {
        token,
        email: target.email,
        expires_at: expiresAt,
      });
    }
    if (resource === "invites" && method === "POST") {
      const email = text(body, "email")?.trim().toLowerCase() ?? "";
      const enterpriseId = text(body, "enterprise_id");
      const target = enterpriseId ? enterprises.get(enterpriseId) : undefined;
      if (!email.includes("@") || !target)
        return respond(422, {
          detail: "A valid email and enterprise are required",
        });
      if ([...users.values()].some((user) => user.email === email))
        return respond(409, {
          detail: "A user with that email already exists",
        });
      if (target.status !== "active")
        return respond(409, { detail: "The enterprise is suspended" });
      const created = issueInvite(email, target.enterprise_id);
      record(actor, "invite.created", {
        enterpriseId: target.enterprise_id,
        target: email,
      });
      return respond(201, created);
    }
    if (resource === "keys" && id && sub === "revoke" && method === "POST") {
      const key = keys.get(id);
      if (!key) return respond(404, { detail: "Not found" });
      if (key.revoked_at === null) {
        key.revoked_at = isoNow();
        record(actor, "key.revoked", {
          enterpriseId: key.enterprise_id,
          target: key.key_id,
          detail: { name: key.name, visible_prefix: key.visible_prefix },
        });
      }
      return respond(200, keyView(key));
    }
    if (resource === "audit" && method === "GET") {
      const before = Number(url.searchParams.get("before") ?? Infinity);
      const limit = Number(
        url.searchParams.get("limit") ?? AUDIT_DEFAULT_LIMIT,
      );
      const older = audit
        .filter((event) => event.event_id < before)
        .sort((a, b) => b.event_id - a.event_id);
      const events = older.slice(0, limit);
      return respond(200, {
        events,
        next_cursor:
          older.length > limit ? events[events.length - 1].event_id : null,
      });
    }
    return respond(404, { detail: "Not found" });
  }

  function member(
    method: string,
    parts: string[],
    body: unknown,
    authorization: string | undefined,
    respond: Respond,
  ) {
    const caller = requireRole(authorization, "enterprise_member", respond);
    if (!caller) return;
    const { user } = caller;
    const enterpriseId = user.enterprise_id as string;
    const [resource, id, sub] = parts;
    if (resource !== "keys") return respond(404, { detail: "Not found" });
    if (!id && method === "GET")
      return respond(200, {
        keys: [...keys.values()]
          .filter((key) => key.enterprise_id === enterpriseId)
          .map(keyView),
      });
    if (!id && method === "POST") {
      const name = text(body, "name")?.trim() ?? "";
      if (!name || name.length > 80)
        return respond(422, { detail: "name must be 1 to 80 characters" });
      // Like the worker, key names need not be unique; its only 409s are account states.
      if (nextKeyRefusal !== null) {
        const detail = nextKeyRefusal;
        nextKeyRefusal = null;
        return respond(409, { detail });
      }
      counters.key += 1;
      const token = `aw_live_TEST_${String(counters.key).padStart(4, "0")}_${"x".repeat(24)}`;
      const key: Key = {
        key_id: fixtureId("key", counters.key),
        enterprise_id: enterpriseId,
        name,
        visible_prefix: token.slice(0, KEY_PREFIX_LENGTH),
        created_by: user.user_id,
        created_at: isoNow(),
        last_used_at: null,
        revoked_at: null,
      };
      keys.set(key.key_id, key);
      record(user, "key.created", {
        enterpriseId,
        target: key.key_id,
        detail: { name, visible_prefix: key.visible_prefix },
      });
      return respond(201, {
        key_id: key.key_id,
        name: key.name,
        visible_prefix: key.visible_prefix,
        token,
      });
    }
    if (id && sub === "revoke" && method === "POST") {
      const key = keys.get(id);
      // A key of another enterprise is indistinguishable from an unknown one.
      if (!key || key.enterprise_id !== enterpriseId)
        return respond(404, { detail: "Not found" });
      if (key.revoked_at === null) {
        key.revoked_at = isoNow();
        record(user, "key.revoked", {
          enterpriseId,
          target: key.key_id,
          detail: { name: key.name, visible_prefix: key.visible_prefix },
        });
      }
      return respond(200, keyView(key));
    }
    return respond(404, { detail: "Not found" });
  }

  function issueInvite(email: string, enterpriseId: string) {
    counters.invite += 1;
    const token = `aw_invite_TEST_${String(counters.invite).padStart(4, "0")}`;
    const expiresAt = new Date(Date.now() + INVITE_LIFETIME_MS).toISOString();
    invites.set(token, {
      email,
      enterprise_id: enterpriseId,
      expires_at: expiresAt,
      used: false,
    });
    return { token, email, expires_at: expiresAt };
  }

  /**
   * Answers `/v1/auth`, `/v1/admin` and `/v1/enterprise` requests and returns true; any other
   * path returns false so the caller can serve it.
   */
  function handle(
    method: string,
    url: URL,
    body: unknown,
    authorization: string | undefined,
    respond: Respond,
  ): boolean {
    const parts = url.pathname.split("/").filter(Boolean);
    if (parts[0] !== "v1") return false;
    if (parts[1] === "auth") {
      auth(method, parts[2] ?? "", body, authorization, respond);
      return true;
    }
    if (parts[1] === "admin") {
      admin(method, parts.slice(2), url, body, authorization, respond);
      return true;
    }
    if (parts[1] === "enterprise") {
      member(method, parts.slice(2), body, authorization, respond);
      return true;
    }
    return false;
  }

  /**
   * Which live runs a caller may list, as a predicate on the run id, or a status to answer.
   * A request without a credential is the open fixture the existing browser tests use and
   * sees every run; a credential that is not a live session is refused.
   */
  function liveScope(
    authorization: string | undefined,
    enterpriseParam: string | null,
  ): { status: number } | { allows: (runId: string) => boolean } {
    if (authorization === undefined) return { allows: () => true };
    const found = principalOf(authorization);
    if (found.kind === "unauthenticated") return { status: 401 };
    if (found.kind === "suspended") return { status: 403 };
    const { user } = found.principal;
    if (user.role === "enterprise_member")
      return {
        allows: (runId) => runEnterprise.get(runId) === user.enterprise_id,
      };
    if (enterpriseParam === null) return { allows: () => true };
    if (enterpriseParam === "unassigned")
      return { allows: (runId) => !runEnterprise.has(runId) };
    return { allows: (runId) => runEnterprise.get(runId) === enterpriseParam };
  }

  /**
   * The scope a scoped read covers, as one key, the way the worker's `read_scope` decides it: a
   * member's own enterprise id (whatever `?enterprise=` says), an admin's chosen enterprise id or
   * "unassigned", and "all" for an admin without a scope or a request without a session.
   */
  function scopeKey(
    authorization: string | undefined,
    enterpriseParam: string | null,
  ): { status: number } | { key: string } {
    if (authorization === undefined) return { key: "all" };
    const found = principalOf(authorization);
    if (found.kind === "unauthenticated") return { status: 401 };
    if (found.kind === "suspended") return { status: 403 };
    const { user } = found.principal;
    if (user.role === "enterprise_member")
      return { key: user.enterprise_id ?? "none" };
    return { key: enterpriseParam ?? "all" };
  }

  /** Test-only controls under `/__control/identity/*`. */
  function control(
    method: string,
    parts: string[],
    body: unknown,
    respond: Respond,
  ): boolean {
    if (method === "POST" && parts[0] === "invite") {
      const email = text(body, "email");
      const enterpriseId =
        text(body, "enterprise_id") ?? SEEDED_ENTERPRISE.enterpriseId;
      if (!email || !enterprises.has(enterpriseId)) {
        respond(400, {
          detail: "email and an existing enterprise are required",
        });
        return true;
      }
      respond(200, issueInvite(email.toLowerCase(), enterpriseId));
      return true;
    }
    if (method === "POST" && parts[0] === "enterprise") {
      const name = text(body, "name");
      const slug = text(body, "slug");
      if (!name || !slug) {
        respond(400, { detail: "name and slug are required" });
        return true;
      }
      respond(200, { enterprise_id: addEnterprise(name, slug).enterprise_id });
      return true;
    }
    if (method === "POST" && parts[0] === "refuse-next-key") {
      nextKeyRefusal = text(body, "detail") ?? "User is deactivated";
      respond(204);
      return true;
    }
    if (method === "POST" && parts[0] === "expire-sessions") {
      for (const session of sessions.values()) session.expired = true;
      respond(204);
      return true;
    }
    if (method === "PUT" && parts[0] === "run-enterprise") {
      const enterpriseId = text(body, "enterprise_id");
      if (enterpriseId) runEnterprise.set(parts[1], enterpriseId);
      else runEnterprise.delete(parts[1]);
      respond(204);
      return true;
    }
    if (method === "PUT" && parts[0] === "analysis") {
      const mode = text(body, "mode");
      if (!isAnalysisMode(mode)) {
        respond(400, {
          detail: "mode must be scripted, empty, down or no-run-times",
        });
        return true;
      }
      analysisMode = mode;
      respond(204);
      return true;
    }
    if (method === "GET" && parts[0] === "audit-actions") {
      respond(
        200,
        audit.map((event) => event.action),
      );
      return true;
    }
    return false;
  }

  return { handle, liveScope, scopeKey, control, reset };
}
export type IdentityFixture = ReturnType<typeof createIdentityFixture>;
