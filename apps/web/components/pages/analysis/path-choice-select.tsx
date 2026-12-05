"use client";

import type { Route } from "next";
import { useRouter } from "next/navigation";
import { useTransition } from "react";
import {
  FilterSelect,
  useNavigatingChoice,
} from "@/components/ui/filter-select";

/** One menu entry: its words and the Analysis page URL it opens (lib/routes.ts `analysis`). */
export type PathChoice = { href: Route; label: string };

/**
 * A menu for the "Passed vs failed paths" task or model server. Each option's value is the
 * URL it opens, built on the server, so the choice lives in `?task=` and `?server=` and
 * survives a reload or a shared link, and no option value is reserved for "every server".
 */
export function PathChoiceSelect({
  label,
  choices,
  current,
}: {
  label: string;
  choices: readonly PathChoice[];
  /** The href of the choice the page shows. */
  current: Route;
}) {
  const router = useRouter();
  const [pending, startTransition] = useTransition();
  const choice = useNavigatingChoice((value) => {
    const chosen = choices.find((entry) => entry.href === value);
    if (!chosen || chosen.href === current) return;
    startTransition(() => router.push(chosen.href, { scroll: false }));
  });
  return (
    <div className="min-w-0" aria-busy={pending}>
      <FilterSelect
        label={label}
        caption
        value={current}
        options={choices.map((entry) => ({
          value: entry.href,
          label: entry.label,
        }))}
        // The caption form nests the value under its caption, out of reach of the trigger's own
        // one-line clamp, so a long task name is truncated here instead of running under the arrow.
        className="w-full max-w-full sm:w-auto sm:max-w-[28rem] [&_[data-slot=select-value]]:block [&_[data-slot=select-value]]:max-w-full [&_[data-slot=select-value]]:truncate"
        {...choice}
      />
    </div>
  );
}
