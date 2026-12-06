import { z } from "zod";
import {
  customerHealthSchema,
  serverLoadSchema,
} from "./admin-analysis-schema";
import {
  enterpriseProfileSchema,
  profileTotalsSchema,
  type EnterpriseProfile,
} from "./enterprise-profile";
import { LIVE_API_TIMEOUT_MS } from "./live-api";

// A client for the worker's identity API (api/openapi/identity.json). The base URL and fetch
// are passed in: sign-in calls use plain `fetch` with an explicit token, and the admin and
// enterprise routes use `workerFetch`, which adds the signed-in session as the bearer.
// Failure messages come from the worker, which never echoes request values, or are fixed
// text, so a password cannot leak into a message.

export type IdentityFailure =
  | {
      kind:
        | "unauthenticated"
        | "forbidden"
        | "not_found"
        | "conflict"
        | "invalid_request"
        | "unavailable"
        | "invalid_response";
      message: string;
    }
  | {
      kind: "rate_limited";
      message: string;
      /** From `Retry-After`; null when the worker sent none we can read. */
      retryAfterSeconds: number | null;
    };
export type IdentityResult<T> =
  { ok: true; data: T } | ({ ok: false } & IdentityFailure);

const timestamp = z.iso.datetime({ offset: true });
const role = z.enum(["platform_admin", "enterprise_member"]);
const userStatus = z.enum(["active", "deactivated"]);
const enterpriseStatus = z.enum(["active", "suspended"]);

export const userSchema = z.object({
  user_id: z.uuid(),
  email: z.string(),
  role,
  status: userStatus,
});
export const enterpriseRefSchema = z.object({
  enterprise_id: z.uuid(),
  name: z.string(),
  status: enterpriseStatus,
});
export const meSchema = z.object({
  user: userSchema,
  enterprise: enterpriseRefSchema.nullable(),
});
const sessionSchema = z.object({
  session_token: z.string().min(1),
  expires_at: timestamp,
  user: userSchema,
});
const enterpriseSchema = z.object({
  enterprise_id: z.uuid(),
  name: z.string(),
  slug: z.string(),
  status: enterpriseStatus,
  created_at: timestamp,
});
const enterpriseSummarySchema = enterpriseSchema.extend({
  run_count: z.number().int(),
  last_run_at: timestamp.nullable(),
  user_count: z.number().int(),
  active_key_count: z.number().int(),
  /** Declared by an admin in the enterprise profile, never measured; null when none declared. */
  declared_gpu_count: z.number().int().nullable(),
  declared_node_count: z.number().int().nullable(),
});
/**
 * The worker answers a profile with every unset field as `null`; this schema reads "not provided"
 * as absent, so a field is either given or missing, never a null to be mistaken for zero.
 */
const withoutNulls = (value: unknown): unknown =>
  Array.isArray(value)
    ? value.map(withoutNulls)
    : value && typeof value === "object"
      ? Object.fromEntries(
          Object.entries(value)
            .filter(([, entry]) => entry !== null)
            .map(([key, entry]) => [key, withoutNulls(entry)]),
        )
      : value;
const enterpriseProfileOutSchema = z.object({
  enterprise_id: z.uuid(),
  schema_version: z.number().int().nullable(),
  profile: z.preprocess(withoutNulls, enterpriseProfileSchema.nullable()),
  totals: profileTotalsSchema.nullable(),
  updated_at: timestamp.nullable(),
});
const adminUserSchema = userSchema.extend({
  enterprise_id: z.uuid().nullable(),
  created_at: timestamp,
});
const userStatusSchema = adminUserSchema.extend({
  keys_revoked: z.number().int().nonnegative(),
});
const userSessionsRevokedSchema = adminUserSchema.extend({
  sessions_revoked: z.number().int().nonnegative(),
});
const passwordChangedSchema = z.object({
  other_sessions_revoked: z.number().int().nonnegative(),
});
const inviteSchema = z.object({
  token: z.string().min(1),
  email: z.string(),
  expires_at: timestamp,
});
const keySchema = z.object({
  key_id: z.uuid(),
  enterprise_id: z.uuid(),
  name: z.string(),
  visible_prefix: z.string(),
  created_by: z.uuid().nullable(),
  created_at: timestamp,
  last_used_at: timestamp.nullable(),
  revoked_at: timestamp.nullable(),
});
const keyCreatedSchema = z.object({
  key_id: z.uuid(),
  name: z.string(),
  visible_prefix: z.string(),
  token: z.string().min(1),
});
const auditEventSchema = z.object({
  event_id: z.number().int(),
  at: timestamp,
  actor_user_id: z.uuid().nullable(),
  enterprise_id: z.uuid().nullable(),
  action: z.string(),
  target: z.string().nullable(),
  detail: z.record(z.string(), z.unknown()),
});

/** The two kinds of account the worker issues sessions to. */
export type Role = z.infer<typeof role>;
export type UserOut = z.infer<typeof userSchema>;
export type EnterpriseRef = z.infer<typeof enterpriseRefSchema>;
export type Me = z.infer<typeof meSchema>;
export type SessionOut = z.infer<typeof sessionSchema>;
export type EnterpriseOut = z.infer<typeof enterpriseSchema>;
export type EnterpriseSummary = z.infer<typeof enterpriseSummarySchema>;
export type AdminUser = z.infer<typeof adminUserSchema>;
export type UserStatusOut = z.infer<typeof userStatusSchema>;
export type UserSessionsRevokedOut = z.infer<typeof userSessionsRevokedSchema>;
export type PasswordChangedOut = z.infer<typeof passwordChangedSchema>;
export type InviteOut = z.infer<typeof inviteSchema>;
export type KeyOut = z.infer<typeof keySchema>;
export type KeyCreated = z.infer<typeof keyCreatedSchema>;
export type AuditEvent = z.infer<typeof auditEventSchema>;
export type AuditPage = {
  events: AuditEvent[];
  next_cursor: number | null;
};
export type InviteRequest = {
  email: string;
  role: z.infer<typeof role>;
  enterprise_id?: string | null;
};

const auditPageSchema = z.object({
  events: z.array(auditEventSchema),
  next_cursor: z.number().int().nullable(),
});
const errorBodySchema = z.object({
  detail: z.union([
    z.string(),
    z.array(
      z.looseObject({
        loc: z.array(z.union([z.string(), z.number()])),
        msg: z.string(),
      }),
    ),
  ]),
});

/** FastAPI validation locations start with "body"; the rest names the rejected field. */
function detailText(detail: z.infer<typeof errorBodySchema>["detail"]) {
  if (typeof detail === "string") return detail;
  return detail
    .map(({ loc, msg }) => {
      const field = loc.filter((part) => part !== "body").join(".");
      return field ? `${field}: ${msg}` : msg;
    })
    .join("; ");
}

function retryAfterSeconds(response: Response): number | null {
  const raw = response.headers.get("retry-after");
  if (raw === null || !/^\d+$/.test(raw.trim())) return null;
  return Number(raw.trim());
}

async function failureOf(response: Response): Promise<IdentityFailure> {
  let message: string | null = null;
  try {
    const body = errorBodySchema.safeParse(await response.json());
    if (body.success) message = detailText(body.data.detail);
  } catch {
    // An unreadable error body is classified by its status alone.
  }
  const { status } = response;
  const say = (fallback: string) => message || fallback;
  if (status === 401)
    return { kind: "unauthenticated", message: say("You are not signed in.") };
  if (status === 403)
    return { kind: "forbidden", message: say("This account cannot do that.") };
  if (status === 404) return { kind: "not_found", message: say("Not found.") };
  if (status === 409)
    return {
      kind: "conflict",
      message: say("That conflicts with current data."),
    };
  if (status === 429)
    return {
      kind: "rate_limited",
      message: say("Too many attempts. Try again shortly."),
      retryAfterSeconds: retryAfterSeconds(response),
    };
  if (status === 400 || status === 413 || status === 422)
    return {
      kind: "invalid_request",
      message: say("The identity API rejected the request."),
    };
  return {
    kind: "unavailable",
    message: `The identity API responded with HTTP ${status}.`,
  };
}

export function createIdentityApi(
  baseUrl: string,
  fetchImpl: typeof fetch = fetch,
  { timeoutMs = LIVE_API_TIMEOUT_MS }: { timeoutMs?: number } = {},
) {
  const root = baseUrl.replace(/\/+$/, "");

  async function call<T>(
    method: "GET" | "POST" | "PATCH" | "PUT",
    path: string,
    schema: z.ZodType<T> | null,
    { body, token }: { body?: unknown; token?: string } = {},
  ): Promise<IdentityResult<T>> {
    const timeout = AbortSignal.timeout(timeoutMs);
    const headers = new Headers();
    if (body !== undefined) headers.set("Content-Type", "application/json");
    if (token) headers.set("Authorization", `Bearer ${token}`);
    let response: Response;
    try {
      response = await fetchImpl(`${root}${path}`, {
        method,
        headers,
        cache: "no-store",
        signal: timeout,
        ...(body !== undefined && { body: JSON.stringify(body) }),
      });
    } catch {
      return {
        ok: false,
        kind: "unavailable",
        message: timeout.aborted
          ? `The identity API did not respond within ${timeoutMs / 1000} s.`
          : "The identity API could not be reached.",
      };
    }
    if (!response.ok) return { ok: false, ...(await failureOf(response)) };
    if (schema === null) return { ok: true, data: null as T };
    let parsedBody: unknown;
    try {
      parsedBody = await response.json();
    } catch {
      return {
        ok: false,
        kind: "invalid_response",
        message: "The identity API returned a body that is not JSON.",
      };
    }
    const parsed = schema.safeParse(parsedBody);
    return parsed.success
      ? { ok: true, data: parsed.data }
      : {
          ok: false,
          kind: "invalid_response",
          message: `The identity API response does not match its contract (${parsed.error.issues.length} issue${parsed.error.issues.length === 1 ? "" : "s"}).`,
        };
  }

  const id = encodeURIComponent;
  return {
    login: (email: string, password: string) =>
      call("POST", "/v1/auth/login", sessionSchema, {
        body: { email, password },
      }),
    acceptInvite: (token: string, password: string) =>
      call("POST", "/v1/auth/accept-invite", sessionSchema, {
        body: { token, password },
      }),
    resetPassword: (token: string, password: string) =>
      call("POST", "/v1/auth/reset-password", sessionSchema, {
        body: { token, password },
      }),
    logout: (token: string) => call("POST", "/v1/auth/logout", null, { token }),
    me: (token: string) => call("GET", "/v1/auth/me", meSchema, { token }),
    /** The caller's session stays signed in; the worker ends the user's other sessions. */
    changePassword: (currentPassword: string, newPassword: string) =>
      call("POST", "/v1/auth/change-password", passwordChangedSchema, {
        body: { current_password: currentPassword, new_password: newPassword },
      }),

    listEnterprises: () =>
      call(
        "GET",
        "/v1/admin/enterprises",
        z.object({ enterprises: z.array(enterpriseSummarySchema) }),
      ),
    createEnterprise: (body: {
      name: string;
      slug: string;
      profile?: EnterpriseProfile;
    }) => call("POST", "/v1/admin/enterprises", enterpriseSchema, { body }),
    getEnterpriseProfile: (enterpriseId: string) =>
      call(
        "GET",
        `/v1/admin/enterprises/${id(enterpriseId)}/profile`,
        enterpriseProfileOutSchema,
      ),
    putEnterpriseProfile: (
      enterpriseId: string,
      profile: EnterpriseProfile,
      expectedUpdatedAt: string | null,
    ) =>
      call(
        "PUT",
        `/v1/admin/enterprises/${id(enterpriseId)}/profile`,
        enterpriseProfileOutSchema,
        { body: { profile, expected_updated_at: expectedUpdatedAt } },
      ),
    setEnterpriseStatus: (
      enterpriseId: string,
      status: z.infer<typeof enterpriseStatus>,
    ) =>
      call(
        "PATCH",
        `/v1/admin/enterprises/${id(enterpriseId)}`,
        enterpriseSchema,
        {
          body: { status },
        },
      ),
    listEnterpriseKeys: (enterpriseId: string) =>
      call(
        "GET",
        `/v1/admin/enterprises/${id(enterpriseId)}/keys`,
        z.object({ keys: z.array(keySchema) }),
      ),
    listUsers: (enterpriseId?: string) =>
      call(
        "GET",
        enterpriseId
          ? `/v1/admin/users?enterprise=${id(enterpriseId)}`
          : "/v1/admin/users",
        z.object({ users: z.array(adminUserSchema) }),
      ),
    /** `revokeKeys` (deactivating only) also revokes the SDK keys this user created. */
    setUserStatus: (
      userId: string,
      status: z.infer<typeof userStatus>,
      { revokeKeys = false }: { revokeKeys?: boolean } = {},
    ) =>
      call("PATCH", `/v1/admin/users/${id(userId)}`, userStatusSchema, {
        body: revokeKeys ? { status, revoke_keys: true } : { status },
      }),
    revokeUserSessions: (userId: string) =>
      call(
        "POST",
        `/v1/admin/users/${id(userId)}/sessions/revoke`,
        userSessionsRevokedSchema,
      ),
    createPasswordReset: (userId: string) =>
      call(
        "POST",
        `/v1/admin/users/${id(userId)}/password-reset`,
        inviteSchema,
      ),
    createInvite: (body: InviteRequest) =>
      call("POST", "/v1/admin/invites", inviteSchema, { body }),
    revokeAnyKey: (keyId: string) =>
      call("POST", `/v1/admin/keys/${id(keyId)}/revoke`, keySchema),
    audit: ({ before, limit }: { before?: number; limit?: number } = {}) => {
      const query = new URLSearchParams();
      if (before !== undefined) query.set("before", String(before));
      query.set("limit", String(limit ?? 50));
      return call("GET", `/v1/admin/audit?${query}`, auditPageSchema);
    },
    /** Platform-admin analyses (read-only); the worker judges the customer-health rules. */
    customerHealth: () =>
      call("GET", "/v1/admin/analysis/customer-health", customerHealthSchema),
    /** `days`: whole UTC days ending today (1 to 366); storage figures are all-time. */
    serverLoad: (days: number) =>
      call(
        "GET",
        `/v1/admin/analysis/server-load?days=${encodeURIComponent(String(days))}`,
        serverLoadSchema,
      ),

    listOwnKeys: () =>
      call(
        "GET",
        "/v1/enterprise/keys",
        z.object({ keys: z.array(keySchema) }),
      ),
    createOwnKey: (name: string) =>
      call("POST", "/v1/enterprise/keys", keyCreatedSchema, {
        body: { name },
      }),
    revokeOwnKey: (keyId: string) =>
      call("POST", `/v1/enterprise/keys/${id(keyId)}/revoke`, keySchema),
  };
}
export type IdentityApi = ReturnType<typeof createIdentityApi>;
