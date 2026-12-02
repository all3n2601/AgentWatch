import type { IdentityApi, KeyOut } from "./identity-api";

// What the Settings page shows about an enterprise's SDK keys. The rows carry the visible
// prefix only: the worker returns a key's secret once, at creation, and never in the list,
// and the enterprise and creator ids have no use in the browser, so they are not passed on.

export type KeyRow = {
  keyId: string;
  name: string;
  visiblePrefix: string;
  /** ISO timestamps from the worker. */
  createdAt: string;
  /** Null until the worker has seen the key used. */
  lastUsedAt: string | null;
  revoked: boolean;
  revokedAt: string | null;
};

export type OwnKeysResult =
  { status: "ok"; keys: KeyRow[] } | { status: "unavailable"; message: string };

/** Active keys first, then revoked ones; newest first within each group. */
export function toKeyRows(keys: readonly KeyOut[]): KeyRow[] {
  return keys
    .map((key): KeyRow => ({
      keyId: key.key_id,
      name: key.name,
      visiblePrefix: key.visible_prefix,
      createdAt: key.created_at,
      lastUsedAt: key.last_used_at,
      revoked: key.revoked_at !== null,
      revokedAt: key.revoked_at,
    }))
    .sort(
      (a, b) =>
        Number(a.revoked) - Number(b.revoked) ||
        Date.parse(b.createdAt) - Date.parse(a.createdAt),
    );
}

export async function loadOwnKeysWith(
  identity: Pick<IdentityApi, "listOwnKeys">,
): Promise<OwnKeysResult> {
  const result = await identity.listOwnKeys();
  if (result.ok) return { status: "ok", keys: toKeyRows(result.data.keys) };
  return {
    status: "unavailable",
    message:
      result.kind === "unauthenticated"
        ? "Your session has expired. Sign in again to see your SDK keys."
        : result.kind === "forbidden"
          ? "This account cannot list SDK keys."
          : "SDK keys could not be loaded. Try again in a moment.",
  };
}

/**
 * A timestamp as fixed UTC text. A locale-formatted time would differ between the server
 * render and the browser and mismatch on hydration.
 */
export function formatKeyTime(iso: string): string {
  const time = new Date(iso);
  if (Number.isNaN(time.getTime())) return "unknown";
  return `${time.toISOString().slice(0, 16).replace("T", " ")} UTC`;
}
