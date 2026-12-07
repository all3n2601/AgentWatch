"use client";

import { useRouter } from "next/navigation";
import { Cpu } from "lucide-react";
import { useTransition } from "react";
import {
  FilterSelect,
  useNavigatingChoice,
} from "@/components/ui/filter-select";
import { formatQuantity } from "@/lib/measurement-format";
import type { LiveModelGroup } from "@/lib/live-overview";
import { routes } from "@/lib/routes";

/**
 * Picks which model group the Home shows, from a dropdown that sits on top of the campus.
 * Each choice navigates to its own URL, with the unlabelled group on its own `unlabelled=1`
 * flag so no label value is reserved, and keeps an admin's enterprise scope.
 */
export function LiveModelSelect({
  groups,
  selectedKey,
  enterprise,
}: {
  groups: readonly LiveModelGroup[];
  selectedKey: string;
  enterprise?: string;
}) {
  const router = useRouter();
  const [pending, startTransition] = useTransition();
  const choice = useNavigatingChoice(navigateTo);
  if (groups.length < 2) return null;

  function navigateTo(key: string) {
    const group = groups.find((candidate) => candidate.key === key);
    if (!group || key === selectedKey) return;
    startTransition(() =>
      router.push(
        routes.liveOverview({
          model: group.label ?? undefined,
          unlabelled: group.label === null,
          enterprise,
        }),
      ),
    );
  }

  return (
    <div aria-busy={pending}>
      <FilterSelect
        label="Model"
        icon={Cpu}
        value={selectedKey}
        {...choice}
        options={groups.map((group) => ({
          value: group.key,
          label: `${group.displayName} · ${formatQuantity(group.runs, "count")} ${group.runs === 1 ? "run" : "runs"}`,
        }))}
        className="h-11! w-72 max-w-full"
      />
    </div>
  );
}
