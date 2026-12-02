import type { Role } from "./identity-api";

// The `?enterprise=` filter a platform admin applies to the Runs and Live pages. The worker
// accepts it from platform principals only (members are pinned to their own enterprise and
// the worker ignores the value), and rejects anything but the canonical hyphenated UUID or
// `unassigned`. This module is pure, so client components and tests can import it.

/** Runs recorded by platform principals, which belong to no enterprise. */
export const UNASSIGNED_SCOPE = "unassigned";
/** The page and API query parameter that carries the scope. */
export const ENTERPRISE_PARAM = "enterprise";

const CANONICAL_UUID =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

/**
 * The enterprise UUID (lowercased, as the worker compares it) or `unassigned`; undefined for
 * an absent or unusable value, including a repeated query key, which selects nothing rather
 * than a guess.
 */
export function parseEnterpriseScope(
  raw: string | readonly string[] | null | undefined,
): string | undefined {
  if (typeof raw !== "string") return undefined;
  if (raw === UNASSIGNED_SCOPE) return UNASSIGNED_SCOPE;
  const lowered = raw.toLowerCase();
  return CANONICAL_UUID.test(lowered) ? lowered : undefined;
}

/** True when a value was supplied but is not a usable scope (an absent value is fine). */
export function isMalformedEnterpriseScope(
  raw: string | readonly string[] | null | undefined,
): boolean {
  if (raw === undefined || raw === null || raw === "") return false;
  return parseEnterpriseScope(raw) === undefined;
}

/**
 * The scope that may be sent to the worker for this role: a platform admin's validated
 * value, never a member's. The worker ignores it for members anyway; not sending it keeps
 * the request honest.
 */
export function enterpriseScopeFor(
  role: Role,
  raw: string | readonly string[] | null | undefined,
): string | undefined {
  return role === "platform_admin" ? parseEnterpriseScope(raw) : undefined;
}

/** The selector's value for "no filter"; the select control cannot hold an empty value. */
export const ALL_ENTERPRISES = "all";

/** One enterprise as the selector needs it: plain fields, safe to pass to a client component. */
export type EnterpriseChoice = {
  enterprise_id: string;
  name: string;
  status: "active" | "suspended";
};

export type EnterpriseScopeOption = { value: string; label: string };

/**
 * The selector's choices; `ALL_ENTERPRISES` means no filter. A selected scope that is missing
 * from the loaded list (or when the list could not be read) is still offered, so the control
 * never claims a different scope than the one applied.
 */
export function enterpriseScopeOptions(
  enterprises: readonly EnterpriseChoice[] | null,
  selected?: string,
): EnterpriseScopeOption[] {
  const options: EnterpriseScopeOption[] = [
    { value: ALL_ENTERPRISES, label: "All enterprises" },
    { value: UNASSIGNED_SCOPE, label: "Unassigned runs" },
    ...(enterprises ?? []).map((enterprise) => ({
      value: enterprise.enterprise_id,
      label:
        enterprise.status === "suspended"
          ? `${enterprise.name} (suspended)`
          : enterprise.name,
    })),
  ];
  if (selected && !options.some((option) => option.value === selected))
    options.push({ value: selected, label: `Enterprise ${selected}` });
  return options;
}
