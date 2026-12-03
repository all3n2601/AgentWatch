import type { CSSProperties } from "react";
import {
  percentText,
  secondsInWords,
  type BarSegment,
} from "@/lib/run-analysis-view";
import { cn } from "@/lib/utils";

/**
 * Colours by meaning (docs/design-system.md): waiting is hatched amber, working is solid
 * green in three shades (model, tools, retrieval), time outside the steps is neutral grey and
 * the typical run is the light grey track. Red is never used here: nothing on it is a failure.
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

/** A label fits inside a segment only when the segment is wide enough to hold it. */
const INSIDE_LABEL_SHARE = 0.2;

export function PartSwatch({ id }: { id: string }) {
  return (
    <i
      aria-hidden
      className="size-3.5 shrink-0 rounded-[4px] border border-line"
      style={FILL[id]?.style}
    />
  );
}

/**
 * One proportional bar with its labels on the segments that can hold them and, under it, every
 * segment's name and seconds in words, so a small part is never only a sliver of colour. The
 * bar itself is hidden from assistive technology; `description` says what it shows.
 */
export function PartBar({
  segments,
  description,
  scale = 1,
  size = "large",
  showList = true,
  className,
}: {
  segments: readonly BarSegment[];
  description: string;
  /** The bar's length relative to the widest bar in its list, 0 to 1. */
  scale?: number;
  size?: "large" | "small";
  showList?: boolean;
  className?: string;
}) {
  return (
    <figure className={cn("min-w-0 space-y-2", className)}>
      <figcaption className="sr-only">{description}</figcaption>
      <div className="w-full" aria-hidden>
        <div
          className={cn(
            "flex gap-[2px] overflow-hidden rounded-lg",
            size === "large" ? "h-9" : "h-6",
          )}
          style={{ width: `${Math.max(scale, 0.02) * 100}%` }}
        >
          {segments.map((segment) => (
            <span
              key={segment.id}
              className={cn(
                "flex h-full min-w-[3px] items-center overflow-hidden px-1.5 text-xs font-medium whitespace-nowrap first:rounded-l-lg last:rounded-r-lg",
                FILL[segment.id]?.text,
                segment.id === "typical" && "border border-line",
              )}
              style={{
                ...FILL[segment.id]?.style,
                width: `${segment.share * 100}%`,
              }}
            >
              {segment.share * scale >= INSIDE_LABEL_SHARE && (
                <span className="truncate">
                  {segment.label} · {secondsInWords(segment.seconds)}
                </span>
              )}
            </span>
          ))}
        </div>
      </div>
      {showList && (
        <ul
          className="flex flex-wrap gap-x-5 gap-y-1 text-sm text-ink"
          aria-hidden
        >
          {segments.map((segment) => (
            <li key={segment.id} className="flex items-center gap-2">
              <PartSwatch id={segment.id} />
              <span>{segment.label}</span>
              <span className="text-ink-muted tabular-nums">
                {secondsInWords(segment.seconds)}
                {size === "large" &&
                  segment.id !== "typical" &&
                  ` (${percentText(segment.share)})`}
              </span>
            </li>
          ))}
        </ul>
      )}
    </figure>
  );
}
