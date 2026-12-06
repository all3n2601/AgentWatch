import { MS_PER_DAY } from "./analysis-format";

// How many things were created in each of the last weeks, for the "New ..." summary cells on the
// platform-admin list pages. Weeks are the seven days ending at `asOf`, not calendar weeks.

export const NEW_WEEKS = 12;
const MS_PER_WEEK = 7 * MS_PER_DAY;

export type WeeklyCounts = {
  /** Oldest week first; the last entry is the seven days ending at `asOf`. */
  weeks: number[];
  /** Everything created inside the window. */
  total: number;
};

/**
 * Counts `createdAt` times per week. A time that is not a date, lies after `asOf` (clock skew)
 * or is older than the window is left out, never counted in the nearest week.
 */
export function weeklyCounts(
  createdAt: readonly string[],
  asOf: string,
  weekCount: number = NEW_WEEKS,
): WeeklyCounts {
  const asOfMs = Date.parse(asOf);
  const weeks = Array.from({ length: weekCount }, () => 0);
  let total = 0;
  for (const iso of createdAt) {
    const ageMs = asOfMs - Date.parse(iso);
    if (!Number.isFinite(ageMs) || ageMs < 0) continue;
    const weeksAgo = Math.floor(ageMs / MS_PER_WEEK);
    if (weeksAgo >= weekCount) continue;
    weeks[weekCount - 1 - weeksAgo] += 1;
    total += 1;
  }
  return { weeks, total };
}
