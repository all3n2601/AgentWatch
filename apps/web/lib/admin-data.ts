import type { CustomerHealth, ServerLoad } from "./admin-analysis-schema";
import { overviewView, type OverviewView } from "./admin-overview-view";
import type {
  AdminUser,
  AuditEvent,
  EnterpriseSummary,
  IdentityApi,
  IdentityFailure,
  KeyOut,
  Role,
} from "./identity-api";
import type { EnterpriseProfile, ProfileTotals } from "./enterprise-profile";
import type { LiveApi } from "./live-api";
import { MAX_LIVE_CURSOR } from "./live-api-schema";
import { toKeyRows, type KeyRow } from "./own-keys";

// What the platform admin pages show, read through injected clients so tests can drive them.
// Each section loads on its own and reports `unavailable` when the worker cannot answer, which
// is not the same as an empty list: an admin must not read an outage as "no users" or "no
// runs". Rows carry plain fields only; a key's secret never reaches these pages (the worker
// returns the prefix only), and audit detail is rendered as text with secret-looking values
// hidden as a second line of defence.

export type Loaded<T> =
  { status: "ok"; data: T } | { status: "unavailable"; message: string };

/** The enterprise page's recent-runs table shows this many; the scoped Runs view has the rest. */
export const RECENT_RUN_LIMIT = 10;
export const AUDIT_PAGE_LIMIT = 50;

function unavailable(
  what: string,
  failure: IdentityFailure | { kind: string; message: string },
  verb = "loaded",
): { status: "unavailable"; message: string } {
  const detail =
    failure.kind === "unauthenticated"
      ? "Your session has expired. Sign in again."
      : failure.kind === "forbidden"
        ? "This account cannot read it."
        : "Try again in a moment.";
  return {
    status: "unavailable",
    message: `${what} could not be ${verb}. ${detail}`,
  };
}

const byText = (a: string, b: string) =>
  a.localeCompare(b, "en", { sensitivity: "base" });

export type EnterpriseRow = {
  enterpriseId: string;
  name: string;
  slug: string;
  status: "active" | "suspended";
  createdAt: string;
  runCount: number;
  /** Null when the enterprise has no recorded run; not the same as a zero timestamp. */
  lastRunAt: string | null;
  userCount: number;
  activeKeyCount: number;
  /** Declared in the enterprise profile, never measured; null when no cluster is declared. */
  declaredGpuCount: number | null;
  declaredNodeCount: number | null;
};

function toEnterpriseRow(summary: EnterpriseSummary): EnterpriseRow {
  return {
    enterpriseId: summary.enterprise_id,
    name: summary.name,
    slug: summary.slug,
    status: summary.status,
    createdAt: summary.created_at,
    runCount: summary.run_count,
    lastRunAt: summary.last_run_at,
    userCount: summary.user_count,
    activeKeyCount: summary.active_key_count,
    declaredGpuCount: summary.declared_gpu_count,
    declaredNodeCount: summary.declared_node_count,
  };
}

export async function loadEnterpriseListWith(
  identity: Pick<IdentityApi, "listEnterprises">,
): Promise<Loaded<EnterpriseRow[]>> {
  const result = await identity.listEnterprises();
  if (!result.ok) return unavailable("Enterprises", result);
  return {
    status: "ok",
    data: result.data.enterprises
      .map(toEnterpriseRow)
      .sort((a, b) => byText(a.name, b.name)),
  };
}

const UUID_SHAPE =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** True for the UUID shape the worker uses for enterprise ids; anything else is not one. */
export const isEnterpriseId = (value: string) => UUID_SHAPE.test(value);

export type EnterpriseLookup =
  | { status: "ok"; enterprise: EnterpriseRow }
  | { status: "not_found" }
  | { status: "unavailable"; message: string };

/** The worker has no single-enterprise read, so the page's enterprise comes from the list. */
export async function loadEnterpriseWith(
  identity: Pick<IdentityApi, "listEnterprises">,
  enterpriseId: string,
): Promise<EnterpriseLookup> {
  const list = await loadEnterpriseListWith(identity);
  if (list.status === "unavailable") return list;
  const wanted = enterpriseId.toLowerCase();
  const found = list.data.find((row) => row.enterpriseId === wanted);
  return found ? { status: "ok", enterprise: found } : { status: "not_found" };
}

export type UserRow = {
  userId: string;
  email: string;
  role: Role;
  status: "active" | "deactivated";
  createdAt: string;
  /**
   * Active SDK keys this user created, which the Deactivate dialog's key option would revoke. Null when
   * the enterprise's key list could not be read; not the same as zero.
   */
  activeKeysCreated: number | null;
};

function toUserRow(user: AdminUser, activeKeysCreated: number | null): UserRow {
  return {
    userId: user.user_id,
    email: user.email,
    role: user.role,
    status: user.status,
    createdAt: user.created_at,
    activeKeysCreated,
  };
}

/**
 * Active keys per creator in one enterprise's key list. A member creates keys only in their own
 * enterprise, so for this enterprise's users the count is what the worker's deactivation with
 * `revoke_keys` revokes (every active key whose `created_by` is the user).
 */
function activeKeysByCreator(
  keys: readonly Pick<KeyOut, "created_by" | "revoked_at">[],
): Map<string, number> {
  const counts = new Map<string, number>();
  for (const key of keys)
    if (key.created_by !== null && key.revoked_at === null)
      counts.set(key.created_by, (counts.get(key.created_by) ?? 0) + 1);
  return counts;
}

/**
 * The enterprise's users with how many active keys each created. The key list is read beside
 * the users; when it cannot be read the users still load and each count is null (unknown).
 */
export async function loadEnterpriseUsersWith(
  identity: Pick<IdentityApi, "listUsers" | "listEnterpriseKeys">,
  enterpriseId: string,
): Promise<Loaded<UserRow[]>> {
  const [result, keys] = await Promise.all([
    identity.listUsers(enterpriseId),
    identity.listEnterpriseKeys(enterpriseId),
  ]);
  if (!result.ok) return unavailable("Users", result);
  const counts = keys.ok ? activeKeysByCreator(keys.data.keys) : null;
  return {
    status: "ok",
    data: result.data.users
      .map((user) =>
        toUserRow(user, counts ? (counts.get(user.user_id) ?? 0) : null),
      )
      .sort((a, b) => byText(a.email, b.email)),
  };
}

export async function loadEnterpriseKeysWith(
  identity: Pick<IdentityApi, "listEnterpriseKeys">,
  enterpriseId: string,
): Promise<Loaded<KeyRow[]>> {
  const result = await identity.listEnterpriseKeys(enterpriseId);
  if (!result.ok) return unavailable("SDK keys", result);
  return { status: "ok", data: toKeyRows(result.data.keys) };
}

/** An enterprise's declared profile and the sums of its declared clusters; null when none. */
export type EnterpriseProfileData = {
  profile: EnterpriseProfile;
  totals: ProfileTotals;
  updatedAt: string;
} | null;

export async function loadEnterpriseProfileWith(
  identity: Pick<IdentityApi, "getEnterpriseProfile">,
  enterpriseId: string,
): Promise<Loaded<EnterpriseProfileData>> {
  const result = await identity.getEnterpriseProfile(enterpriseId);
  if (!result.ok) return unavailable("The enterprise profile", result);
  const { profile, totals, updated_at: updatedAt } = result.data;
  return {
    status: "ok",
    data:
      profile === null || totals === null || updatedAt === null
        ? null
        : { profile, totals, updatedAt },
  };
}

export type RecentRunRow = {
  runId: string;
  taskId: string;
  state: string;
  createdAt: string;
  updatedAt: string;
};

/**
 * The newest live runs of the enterprise `api` was built for (`serverLiveApi(enterpriseId)`
 * filters by it). Live runs only: saved research history has no enterprise.
 */
export async function loadEnterpriseRunsWith(
  api: Pick<LiveApi, "runPage">,
): Promise<Loaded<{ runs: RecentRunRow[]; hasMore: boolean }>> {
  const result = await api.runPage();
  if (!result.ok) return unavailable("Recent runs", result, "read");
  const { runs, next_cursor } = result.data;
  return {
    status: "ok",
    data: {
      runs: runs.slice(0, RECENT_RUN_LIMIT).map((run) => ({
        runId: run.run_id,
        taskId: run.registration.task_id,
        state: run.state,
        createdAt: run.created_at,
        updatedAt: run.updated_at,
      })),
      hasMore: runs.length > RECENT_RUN_LIMIT || next_cursor !== null,
    },
  };
}

/** Customer health as the worker judged it; `unavailable` is not the same as no companies. */
export async function loadCustomerHealthWith(
  identity: Pick<IdentityApi, "customerHealth">,
): Promise<Loaded<CustomerHealth>> {
  const result = await identity.customerHealth();
  if (!result.ok) return unavailable("Customer health", result, "read");
  return { status: "ok", data: result.data };
}

/** Server load over `days` whole UTC days; `unavailable` is not the same as no reports. */
export async function loadServerLoadWith(
  identity: Pick<IdentityApi, "serverLoad">,
  days: number,
): Promise<Loaded<ServerLoad>> {
  const result = await identity.serverLoad(days);
  if (!result.ok) return unavailable("Server load", result, "read");
  return { status: "ok", data: result.data };
}

const AUDIT_CURSOR = /^[1-9]\d{0,15}$/;

/** The `before` query value as a cursor, or undefined for an absent or unusable one. */
export function parseAuditCursor(
  raw: string | readonly string[] | undefined,
): number | undefined {
  if (typeof raw !== "string" || !AUDIT_CURSOR.test(raw)) return undefined;
  const cursor = Number(raw);
  return Number.isSafeInteger(cursor) && cursor <= MAX_LIVE_CURSOR
    ? cursor
    : undefined;
}

const SECRET_KEY =
  /token|secret|password|passwd|credential|authorization|api[_-]?key|hash/i;
const DETAIL_VALUE_MAX_LENGTH = 200;
const HIDDEN = "[hidden]";

function redact(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(redact);
  if (value !== null && typeof value === "object")
    return Object.fromEntries(
      Object.entries(value).map(([key, inner]) => [
        key,
        SECRET_KEY.test(key) ? HIDDEN : redact(inner),
      ]),
    );
  return value;
}

function detailValue(value: unknown): string {
  const shown =
    value === null || value === undefined
      ? "none"
      : typeof value === "string"
        ? value
        : typeof value === "object"
          ? JSON.stringify(redact(value))
          : String(value);
  return shown.length > DETAIL_VALUE_MAX_LENGTH
    ? `${shown.slice(0, DETAIL_VALUE_MAX_LENGTH)}…`
    : shown;
}

/**
 * An audit event's detail as one line of plain text for React to escape. The worker keeps
 * secrets out of audit rows; values under secret-looking keys are hidden here anyway.
 */
export function formatAuditDetail(detail: Record<string, unknown>): string {
  return Object.entries(detail)
    .sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))
    .map(
      ([key, value]) =>
        `${key}: ${SECRET_KEY.test(key) ? HIDDEN : detailValue(value)}`,
    )
    .join("; ");
}

export type AuditRow = {
  eventId: number;
  at: string;
  /** Null for an event no user caused (for example a failed sign-in). */
  actor: { userId: string; email: string | null } | null;
  action: string;
  target: string | null;
  detail: string;
};

export type AuditPageView =
  | {
      status: "ok";
      events: AuditRow[];
      /** The `before` value of the next, older page; null on the last page. */
      nextCursor: number | null;
      /** The cursor this page was read with; undefined for the newest page. */
      before: number | undefined;
      /** The request carried a cursor that could not be used, so the newest page is shown. */
      cursorIgnored: boolean;
      /** False when the user list could not be read, so actors are shown as ids. */
      actorsResolved: boolean;
    }
  | { status: "unavailable"; message: string };

function toAuditRow(
  event: AuditEvent,
  emails: ReadonlyMap<string, string>,
): AuditRow {
  return {
    eventId: event.event_id,
    at: event.at,
    actor: event.actor_user_id
      ? {
          userId: event.actor_user_id,
          email: emails.get(event.actor_user_id) ?? null,
        }
      : null,
    action: event.action,
    target: event.target,
    detail: formatAuditDetail(event.detail),
  };
}

export async function loadAuditPageWith(
  identity: Pick<IdentityApi, "audit" | "listUsers">,
  rawBefore: string | readonly string[] | undefined,
): Promise<AuditPageView> {
  const before = parseAuditCursor(rawBefore);
  const supplied = rawBefore !== undefined && rawBefore !== "";
  const [page, users] = await Promise.all([
    identity.audit({
      ...(before !== undefined && { before }),
      limit: AUDIT_PAGE_LIMIT,
    }),
    identity.listUsers(),
  ]);
  if (!page.ok) return unavailable("The audit log", page);
  const emails = new Map(
    users.ok ? users.data.users.map((user) => [user.user_id, user.email]) : [],
  );
  return {
    status: "ok",
    events: page.data.events.map((event) => toAuditRow(event, emails)),
    nextCursor: page.data.next_cursor,
    before,
    cursorIgnored: supplied && before === undefined,
    actorsResolved: users.ok,
  };
}

/** The Overview lists this many of the newest audit events; the Audit log has the rest. */
export const RECENT_AUDIT_LIMIT = 5;

export type AdminOverviewData = {
  health: Loaded<OverviewView>;
  audit: Loaded<AuditRow[]>;
};

/**
 * What the Overview shows: the Customer health summary and the newest audit events, read in
 * parallel. Each section reports `unavailable` on its own, so an audit outage never hides the
 * health figures and a health outage never reads as zero runs or an empty audit log.
 */
export async function loadAdminOverviewWith(
  identity: Pick<IdentityApi, "customerHealth" | "audit" | "listUsers">,
): Promise<AdminOverviewData> {
  const [health, audit] = await Promise.all([
    loadCustomerHealthWith(identity),
    loadAuditPageWith(identity, undefined),
  ]);
  return {
    health:
      health.status === "ok"
        ? { status: "ok", data: overviewView(health.data) }
        : health,
    audit:
      audit.status === "ok"
        ? { status: "ok", data: audit.events.slice(0, RECENT_AUDIT_LIMIT) }
        : audit,
  };
}
