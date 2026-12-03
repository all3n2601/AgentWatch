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
 * hatched amber, working is green in three shades (model, tools, retrieval) and time outside
 * the steps is filled mid grey. The time up to a typical run is not a part of the extra time,
 * so it is an empty outline, never a fill that could read as one of the parts. Red means only a
 * failed step and orange only a step one path skipped (run-paths-section.tsx); neither
 * appears here.
 */
const HATCH = (line: string, background: string): CSSProperties => ({
  backgroundColor: background,
  backgroundImage: `repeating-linear-gradient(135deg, ${line} 0 2px, transparent 2px 7px)`,
});

/**
 * The time up to a typical run, at the start of a run's bar: an empty outline, so it reads
 * as "the normal amount" rather than as one of the filled parts of the extra time.
 */
const TYPICAL_OUTLINE = "border-2 border-ink-muted bg-transparent";

const FILL: Record<string, { style: CSSProperties; text: string }> = {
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

/** The short words written on a bar segment; the caption under the bar has the full names. */
const SHORT_LABEL: Record<string, string> = {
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

/** A bar's width as a share of its container; a bar is never drawn narrower than a sliver. */
const barWidth = (scale: number) => `${Math.max(scale, 0.02) * 100}%`;

/**
 * Past this share of the container the marker's text would run off the right edge, so it
 * is written to the left of the line instead. Typical is under half a slow run, so this is
 * rare.
 */
const MARKER_FLIP_SHARE = 0.55;

/**
 * One slow run: a bar of its run time, on one scale for every listed run, with a marker line
 * at its task's typical time. The marker sits above the bar, so it never covers a segment,
 * and says its time in text. The bar starts with an outline up to typical and colours the
 * extra time by part, each labelled on the bar where it fits. The bar is hidden from
 * assistive technology: the marker and the caption under the bar say every number it draws.
 */
export function SlowRunBar({
  typicalMarker,
  typicalShare,
  runScale,
  segments,
  caption,
}: {
  typicalMarker: string;
  /** Where the typical time falls along the run's bar, 0 to 1. */
  typicalShare: number;
  /** The run bar's length relative to the slowest listed run, 0 to 1. */
  runScale: number;
  /** The run's bar, "typical" first; shares are of the run time. */
  segments: readonly BarSegment[];
  /** Names every part of the extra time in words. */
  caption: string;
}) {
  const flip = typicalShare * runScale > MARKER_FLIP_SHARE;
  return (
    <figure className="@container min-w-0">
      <div className="relative h-6" style={{ width: barWidth(runScale) }}>
        <span
          className={cn(
            "absolute inset-y-0 flex items-start text-xs leading-4 font-semibold whitespace-nowrap text-ink tabular-nums",
            flip
              ? "-translate-x-full border-r-2 border-ink pr-1.5"
              : "-translate-x-px border-l-2 border-ink pl-1.5",
          )}
          style={{ left: `${typicalShare * 100}%` }}
          data-testid="slow-run-typical-marker"
        >
          {typicalMarker}
        </span>
      </div>
      <div
        aria-hidden
        className="flex h-8 gap-[2px] overflow-hidden rounded-md"
        style={{ width: barWidth(runScale) }}
      >
        {segments.map((segment) => {
          if (segment.id === "typical")
            return (
              <span
                key={segment.id}
                className={cn("h-full shrink-0 rounded-l-md", TYPICAL_OUTLINE)}
                style={{ width: `${segment.share * 100}%` }}
              />
            );
          const labelClass = insideLabelClass(segment.share * runScale);
          return (
            <span
              key={segment.id}
              className={cn(
                "flex h-full min-w-[3px] items-center overflow-hidden px-2 text-xs font-medium whitespace-nowrap last:rounded-r-md",
                FILL[segment.id]?.text,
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
      <figcaption className="pt-2 text-sm text-ink">{caption}</figcaption>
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
