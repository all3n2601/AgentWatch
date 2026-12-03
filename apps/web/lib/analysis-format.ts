import { MISSING_VALUE } from "./measurement-format";

// Plain-words formatting for the admin analyses: units are written out ("3 days", "1.1
// gigabytes"), times are UTC, and a missing value is the dash, never zero. Gigabytes and
// megabytes are decimal (1 gigabyte = 1,000,000,000 bytes).

const integer = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });

export const MS_PER_MINUTE = 60_000;
export const MS_PER_HOUR = 3_600_000;
export const MS_PER_DAY = 86_400_000;
/** Durations up to this long read in hours; longer ones in days. */
const HOURS_UP_TO_MS = 48 * MS_PER_HOUR;

export function formatCount(value: number): string {
  return integer.format(value);
}

/** "1 run", "3 runs"; `many` for irregular plurals. */
export function plural(value: number, one: string, many = `${one}s`): string {
  return `${formatCount(value)} ${value === 1 ? one : many}`;
}

export function formatDecimal(value: number, digits: number): string {
  return value.toLocaleString("en-US", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

/** An elapsed time in words: "under a minute", "34 minutes", "5 hours", "3 days". */
export function durationWords(ms: number): string {
  const magnitude = Math.abs(ms);
  if (magnitude < MS_PER_MINUTE) return "under a minute";
  if (magnitude < MS_PER_HOUR)
    return plural(Math.round(magnitude / MS_PER_MINUTE), "minute");
  if (magnitude < HOURS_UP_TO_MS)
    return plural(Math.round(magnitude / MS_PER_HOUR), "hour");
  return plural(Math.round(magnitude / MS_PER_DAY), "day");
}

/** The time between two instants in words, or null when either is missing. */
export function gapWords(
  from: string | null,
  to: string | null,
): string | null {
  if (from === null || to === null) return null;
  return durationWords(Date.parse(to) - Date.parse(from));
}

/** A share of 0 to 1 as a percentage; a tiny non-zero share never reads as 0%. */
export function percentWords(value: number | null): string {
  if (value === null || !Number.isFinite(value)) return MISSING_VALUE;
  if (value > 0 && value < 0.001) return "under 0.1%";
  if (value < 1 && value > 0.999) return "over 99.9%";
  const percent = value * 100;
  return `${formatDecimal(percent, percent > 0 && percent < 10 ? 1 : 0)}%`;
}

/** A run time in seconds with its unit written out. */
export function secondsWords(value: number | null): string {
  if (value === null || !Number.isFinite(value)) return MISSING_VALUE;
  return `${formatDecimal(value, value < 10 ? 1 : 0)} seconds`;
}

const GIGABYTE = 1e9;
const MEGABYTE = 1e6;
const KILOBYTE = 1e3;

/** Bytes in the largest decimal unit that keeps the number readable. */
export function bytesWords(value: number): string {
  if (value >= GIGABYTE)
    return `${formatDecimal(value / GIGABYTE, 2)} gigabytes`;
  if (value >= MEGABYTE)
    return `${formatDecimal(value / MEGABYTE, value >= 100 * MEGABYTE ? 0 : 1)} megabytes`;
  if (value >= KILOBYTE) return `${formatCount(value / KILOBYTE)} kilobytes`;
  return plural(value, "byte");
}

const MONTHS = [
  "Jan",
  "Feb",
  "Mar",
  "Apr",
  "May",
  "Jun",
  "Jul",
  "Aug",
  "Sep",
  "Oct",
  "Nov",
  "Dec",
] as const;

/** "Nov 11" for a calendar day ("2026-11-11") or an instant, in UTC. */
export function dayLabel(isoDayOrInstant: string): string {
  const date = new Date(
    isoDayOrInstant.length === 10
      ? `${isoDayOrInstant}T00:00:00Z`
      : isoDayOrInstant,
  );
  return `${MONTHS[date.getUTCMonth()]} ${date.getUTCDate()}`;
}

/** "21:20" in UTC. */
export function clockLabel(iso: string): string {
  const date = new Date(iso);
  return `${String(date.getUTCHours()).padStart(2, "0")}:${String(date.getUTCMinutes()).padStart(2, "0")}`;
}

/** "Nov 11, 21:20 UTC". */
export function instantLabel(iso: string): string {
  return `${dayLabel(iso)}, ${clockLabel(iso)} UTC`;
}
