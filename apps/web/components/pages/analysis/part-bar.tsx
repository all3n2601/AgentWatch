import type { CSSProperties } from "react";
import {
  percentText,
  secondsInWords,
  type BarSegment,
  type ExtraPartRow,
} from "@/lib/run-analysis-view";
import { cn } from "@/lib/utils";

/**
 * One colour per meaning across the whole Analysis page (docs/design-system.md): waiting is
 * hatched amber, working is green in three shades (model, tools, retrieval), time outside the
 * steps is mid grey and the typical run is the light grey track. Red means only a failed step
 * and orange only a step one path skipped (run-paths-section.tsx); neither appears here.
 */
const HATCH = (line: string, background: string): CSSProperties => ({
  backgroundColor: background,
  backgroundImage: `repeating-linear-gradient(135deg, ${line} 0 2px, transparent 2px 7px)`,
});

const FILL: Record<string, { style: CSSProperties; text: string }> = {
  typical: {
    style: { background: "var(--aw-bar-track)" },
    text: "text-ink",
  },
  queue: {
    style: HATCH("var(--aw-warning-solid)", "var(--aw-warning-soft)"),
    text: "text-ink",
  },
  model: {
    style: { background: "var(--aw-brand-strong)" },
    text: "text-white",
  },
  tools: { style: { background: "var(--aw-success-solid)" }, text: "text-ink" },
  retrieval: {
    style: { background: "var(--aw-success-line)" },
    text: "text-ink",
  },
  other: { style: { background: "var(--aw-info-solid)" }, text: "text-ink" },
};

/** The short words written on a bar segment; the line beside the bar has the full names. */
const SHORT_LABEL: Record<string, string> = {
  typical: "Typical",
  queue: "Waiting",
  model: "Model",
  tools: "Tools",
  retrieval: "Retrieval",
  other: "Outside steps",
};

/**
 * A label is written on a segment only where the segment is wide enough to hold it (about
 * 150 px for "Waiting 22.4 seconds"). The segment's share of the bar's container, together
 * with a container query on the container's width, decides that without measuring in the
 * browser; `truncate` stays as a last guard.
 */
function insideLabelClass(containerShare: number): string | null {
  if (containerShare >= 0.5) return "inline";
  if (containerShare >= 0.3) return "hidden @lg:inline";
  if (containerShare >= 0.2) return "hidden @3xl:inline";
  return null;
}

/**
 * One run's bar: the typical time first, then the parts that added time, drawn to the scale of
 * the slowest listed run. Only the largest part (and the typical time, when there is room) is
 * labelled on the bar; `extraLine` beside it names every part in words, so a small part is
 * never only a sliver of colour. The bar is hidden from assistive technology; `description`
 * says what it shows.
 */
export function RunPartBar({
  segments,
  largestPart,
  description,
  scale,
}: {
  segments: readonly BarSegment[];
  largestPart: string | null;
  description: string;
  /** The bar's length relative to the slowest listed run, 0 to 1. */
  scale: number;
}) {
  return (
    <figure className="@container min-w-0">
      <figcaption className="sr-only">{description}</figcaption>
      <div
        aria-hidden
        className="flex h-8 gap-[2px] overflow-hidden rounded-lg"
        style={{ width: `${Math.max(scale, 0.02) * 100}%` }}
      >
        {segments.map((segment) => {
          const labelClass =
            segment.id === largestPart || segment.id === "typical"
              ? insideLabelClass(segment.share * scale)
              : null;
          return (
            <span
              key={segment.id}
              className={cn(
                "flex h-full min-w-[3px] items-center overflow-hidden px-2 text-xs font-medium whitespace-nowrap first:rounded-l-lg last:rounded-r-lg",
                FILL[segment.id]?.text,
                segment.id === "typical" && "border border-line",
              )}
              style={{
                ...FILL[segment.id]?.style,
                width: `${segment.share * 100}%`,
              }}
            >
              {labelClass && (
                <span className={cn("truncate", labelClass)}>
                  {SHORT_LABEL[segment.id]} {secondsInWords(segment.seconds)}
                </span>
              )}
            </span>
          );
        })}
      </div>
    </figure>
  );
}

/**
 * "Where the extra time went": one directly labelled bar per part, largest first, scaled to
 * the largest. The largest part is drawn at full strength and the rest lighter in the same
 * colour, so the one that matters stands out while each colour keeps its meaning.
 */
export function ExtraPartChart({
  rows,
  label,
}: {
  rows: readonly ExtraPartRow[];
  /** Accessible name of the list. */
  label: string;
}) {
  return (
    <ul aria-label={label} className="space-y-3">
      {rows.map((row) => (
        <li
          key={row.id}
          className="grid grid-cols-1 gap-x-4 gap-y-1 sm:grid-cols-[12rem_minmax(0,1fr)_auto] sm:items-center"
        >
          <span
            className={cn(
              "text-sm text-ink",
              row.largest ? "font-semibold" : "font-medium",
            )}
          >
            {row.label}
          </span>
          <span
            aria-hidden
            className="h-6 overflow-hidden rounded-md bg-bar-track"
          >
            <span
              className={cn(
                "block h-full rounded-md",
                !row.largest && "opacity-70",
              )}
              style={{
                ...FILL[row.id]?.style,
                width: `${Math.max(row.length, 0.01) * 100}%`,
              }}
            />
          </span>
          <span
            className={cn(
              "text-sm text-ink tabular-nums sm:text-right",
              row.largest ? "font-semibold" : "text-ink-muted",
            )}
          >
            {secondsInWords(row.seconds)}
            {row.share !== null && ` (${percentText(row.share)})`}
          </span>
        </li>
      ))}
    </ul>
  );
}
