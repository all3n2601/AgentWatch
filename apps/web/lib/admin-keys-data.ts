import { type Loaded } from "./admin-data";
import type { IdentityApi, IdentityFailure, KeyOut } from "./identity-api";

// Every SDK key on the platform, read through an injected identity client so tests can drive
// it. The worker lists keys per enterprise, so this reads the enterprise list and then each
// enterprise's keys. The list failing makes the whole page unavailable. One enterprise's key
// read failing does not: the others still show, and the enterprise is named in
// `unreadable` instead of being counted as having no keys. Rows carry the visible prefix only;
// the worker never returns a key's secret or hash in a list.

/** Key reads in flight at once; an admin console has few enterprises, so a small bound is enough. */
export const KEY_READ_CONCURRENCY = 6;

export type AdminKeyRow = {
  keyId: string;
  name: string;
  visiblePrefix: string;
  enterpriseId: string;
  enterpriseName: string;
  /** The creating user's id, or null when the worker records none. */
  createdBy: string | null;
  /** The creator's email when the Users list was read and has them; otherwise null. */
  createdByEmail: string | null;
  /** ISO timestamps from the worker. */
  createdAt: string;
  /** Null until the worker has seen the key used; not the same as an old timestamp. */
  lastUsedAt: string | null;
  revokedAt: string | null;
};

export type UnreadableEnterprise = { enterpriseId: string; name: string };

export type AdminKeysData = {
  /** Keys of the enterprises that read fine, in no particular order. */
  keys: AdminKeyRow[];
  /** Enterprises whose keys could not be read; they are not counted as having zero keys. */
  unreadable: UnreadableEnterprise[];
  /** False when the Users list could not be read, so no creator email is known. */
  creatorsResolved: boolean;
};

type KeysIdentity = Pick<
  IdentityApi,
  "listEnterprises" | "listEnterpriseKeys" | "listUsers"
>;

function enterprisesUnavailable(failure: IdentityFailure): {
  status: "unavailable";
  message: string;
} {
  const detail =
    failure.kind === "unauthenticated"
      ? "Your session has expired. Sign in again."
      : failure.kind === "forbidden"
        ? "This account cannot read them."
        : "Try again in a moment.";
  return {
    status: "unavailable",
    message: `The enterprises could not be read, so their SDK keys cannot be listed. ${detail}`,
  };
}

/**
 * Maps `items` with at most `limit` calls in flight, keeping the input order. Workers take the
 * next index as soon as they finish one, so a slow read never holds up the others.
 */
export async function mapWithConcurrency<T, R>(
  items: readonly T[],
  limit: number,
  work: (item: T) => Promise<R>,
): Promise<R[]> {
  const results = new Array<R>(items.length);
  let next = 0;
  async function worker() {
    while (next < items.length) {
      const index = next++;
      results[index] = await work(items[index]);
    }
  }
  await Promise.all(
    Array.from({ length: Math.min(Math.max(1, limit), items.length) }, worker),
  );
  return results;
}

function toKeyRow(
  key: KeyOut,
  enterprise: { enterpriseId: string; name: string },
  emails: ReadonlyMap<string, string>,
): AdminKeyRow {
  return {
    keyId: key.key_id,
    name: key.name,
    visiblePrefix: key.visible_prefix,
    // The enterprise the key was read from, so the Manage link never points elsewhere.
    enterpriseId: enterprise.enterpriseId,
    enterpriseName: enterprise.name,
    createdBy: key.created_by,
    createdByEmail: key.created_by
      ? (emails.get(key.created_by) ?? null)
      : null,
    createdAt: key.created_at,
    lastUsedAt: key.last_used_at,
    revokedAt: key.revoked_at,
  };
}

export async function loadAdminKeysWith(
  identity: KeysIdentity,
  concurrency: number = KEY_READ_CONCURRENCY,
): Promise<Loaded<AdminKeysData>> {
  const enterprises = await identity.listEnterprises();
  if (!enterprises.ok) return enterprisesUnavailable(enterprises);

  const [users, reads] = await Promise.all([
    identity.listUsers(),
    mapWithConcurrency(
      enterprises.data.enterprises,
      concurrency,
      async (enterprise) => ({
        enterprise,
        result: await identity.listEnterpriseKeys(enterprise.enterprise_id),
      }),
    ),
  ]);

  const emails = new Map<string, string>(
    users.ok ? users.data.users.map((user) => [user.user_id, user.email]) : [],
  );
  const keys: AdminKeyRow[] = [];
  const unreadable: UnreadableEnterprise[] = [];
  for (const { enterprise, result } of reads) {
    if (!result.ok) {
      unreadable.push({
        enterpriseId: enterprise.enterprise_id,
        name: enterprise.name,
      });
      continue;
    }
    for (const key of result.data.keys)
      keys.push(
        toKeyRow(
          key,
          { enterpriseId: enterprise.enterprise_id, name: enterprise.name },
          emails,
        ),
      );
  }
  return {
    status: "ok",
    data: { keys, unreadable, creatorsResolved: users.ok },
  };
}
