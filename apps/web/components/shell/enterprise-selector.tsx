"use client";

import type { Route } from "next";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Building2 } from "lucide-react";
import { useRef, useTransition } from "react";
import { FilterSelect } from "@/components/ui/filter-select";
import {
  ALL_ENTERPRISES,
  ENTERPRISE_PARAM,
  enterpriseScopeOptions,
  type EnterpriseChoice,
  parseEnterpriseScope,
} from "@/lib/enterprise-scope";
import { SECTION_PATHS } from "@/lib/routes";

/**
 * The pages whose data the filter narrows; it is hidden everywhere else. On Home it switches an
 * admin between the dataset Overview (no enterprise) and one enterprise's recorded runs.
 */
const SCOPED_PATHS: readonly string[] = [
  SECTION_PATHS.overview,
  SECTION_PATHS.runs,
  SECTION_PATHS.live,
];
/** Cursors and selections that belong to the previous scope's list or models. */
const RESET_ON_CHANGE = [
  "liveBefore",
  "liveRun",
  "model",
  "unlabelled",
] as const;

/**
 * A platform admin's enterprise filter for the Runs and Live pages, kept in `?enterprise=` so
 * a refresh or a shared link reopens the same view. The worker applies it; for members the
 * workspace never renders this control. `enterprises` is null when the list was unreadable.
 */
export function EnterpriseSelector({
  enterprises,
}: {
  enterprises: readonly EnterpriseChoice[] | null;
}) {
  const pathname = usePathname();
  const router = useRouter();
  const search = useSearchParams();
  const [pending, startTransition] = useTransition();
  // A choice made in the open list waits here until the list has left the page: navigating at
  // once let the new page's render hold the closing list on screen until it finished loading.
  // A choice made by typing on the closed trigger has no list to wait for and navigates now.
  const chosen = useRef<string | null>(null);
  const listOpen = useRef(false);
  if (!SCOPED_PATHS.includes(pathname)) return null;

  const selected = parseEnterpriseScope(search.get(ENTERPRISE_PARAM));
  const options = enterpriseScopeOptions(enterprises, selected);

  function navigateToChoice() {
    const value = chosen.current;
    chosen.current = null;
    if (value !== null) navigateTo(value);
  }

  function navigateTo(value: string) {
    const next = new URLSearchParams(search.toString());
    if (value === ALL_ENTERPRISES) next.delete(ENTERPRISE_PARAM);
    else next.set(ENTERPRISE_PARAM, value);
    for (const param of RESET_ON_CHANGE) next.delete(param);
    const query = next.toString();
    // A computed href, typed as lib/routes.ts types its own builders.
    startTransition(() =>
      router.replace((query ? `${pathname}?${query}` : pathname) as Route),
    );
  }

  return (
    <div className="flex items-center gap-2" aria-busy={pending}>
      <FilterSelect
        label="Enterprise"
        icon={Building2}
        value={selected ?? ALL_ENTERPRISES}
        onValueChange={(value) => {
          if (listOpen.current) chosen.current = value;
          else navigateTo(value);
        }}
        onOpenChange={(open) => {
          listOpen.current = open;
          // A new list starts with no choice; Escape then leaves the scope as it is.
          if (open) chosen.current = null;
        }}
        onClosed={navigateToChoice}
        options={options}
        className="h-11! max-w-56"
      />
      {enterprises === null && (
        <span role="status" className="text-xs text-ink-muted">
          Enterprise list unavailable
        </span>
      )}
    </div>
  );
}
