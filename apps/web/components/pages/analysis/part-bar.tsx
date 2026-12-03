import type { CSSProperties } from "react";
import {
  percentText,
  secondsInWords,
  type BarSegment,
  type ExtraPartRow,
  type SlowRunKeyPart,
  type SlowRunRow,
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

/**
 * `text` colours a label written on the segment. The hatch has no single background colour,
 * so a label on it gets a solid backing of its own to stay readable in both themes.
 */
const FILL: Record<string, { style: CSSProperties; text: string }> = {
  queue: {
    style: HATCH("var(--aw-warning-solid)", "var(--aw-warning-soft)"),
    text: "text-ink [&>span]:rounded-sm [&>span]:bg-surface [&>span]:px-1",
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

/** The short words written on a bar segment; the key under the bar has the full names. */
const SHORT_LABEL: Record<string, string> = {
  queue: "Waiting",
  model: "Model",
  tools: "Tools",
  retrieval: "Retrieval",
  other: "Outside steps",
};

/**
 * A label is written inside its bracket or bar segment only from the container width at which
 * that span is wide enough to hold it, decided by a container query without measuring in the
 * browser. Below that a bracket label moves to its own line above the brackets, with a leader
 * line down to the bracket's start, and a segment label is left off (the key names the part).
 * One entry per container-query size, from narrowest, as literal class names so Tailwind
 * generates them: `inside` shows the label in its span and `outside` on its own line, never
 * both at once.
 */
const BRACKET_FITS = [
  { px: 256, inside: "hidden @3xs:inline", outside: "flex @3xs:hidden" },
  { px: 288, inside: "hidden @2xs:inline", outside: "flex @2xs:hidden" },
  { px: 320, inside: "hidden @xs:inline", outside: "flex @xs:hidden" },
  { px: 384, inside: "hidden @sm:inline", outside: "flex @sm:hidden" },
  { px: 448, inside: "hidden @md:inline", outside: "flex @md:hidden" },
  { px: 512, inside: "hidden @lg:inline", outside: "flex @lg:hidden" },
  { px: 576, inside: "hidden @xl:inline", outside: "flex @xl:hidden" },
  { px: 672, inside: "hidden @2xl:inline", outside: "flex @2xl:hidden" },
  { px: 768, inside: "hidden @3xl:inline", outside: "flex @3xl:hidden" },
  { px: 896, inside: "hidden @4xl:inline", outside: "flex @4xl:hidden" },
  { px: 1024, inside: "hidden @5xl:inline", outside: "flex @5xl:hidden" },
] as const;
const NEVER_FITS = { inside: "hidden", outside: "flex" } as const;

/**
 * Generous widths per character of the labels (the extra label is larger and bolder), plus
 * room for a bracket's end ticks and a short line either side, or a segment's padding. An
 * over-estimate only moves or drops a label; it never lets two labels overlap.
 */
const SMALL_LABEL_CHAR_PX = 6.8;
const EXTRA_LABEL_CHAR_PX = 8.4;
const BRACKET_ENDS_PX = 36;
const SEGMENT_PADDING_PX = 28;

function labelFit(
  label: string,
  charPx: number,
  paddingPx: number,
  containerShare: number,
) {
  if (containerShare <= 0) return NEVER_FITS;
  const neededPx = label.length * charPx + paddingPx;
  return (
    BRACKET_FITS.find((fit) => fit.px * containerShare >= neededPx) ??
    NEVER_FITS
  );
}

/** Bracket and leader lines use the text colour, for full contrast in both themes. */
const BRACKET_LINE = "border-ink";
const NORMAL_TEXT = "text-xs font-medium text-ink-muted";
const EXTRA_TEXT = "text-sm font-semibold text-ink";

/** "|—— label ——|": end ticks and a line either side of the label, across the bracket's width. */
function Bracket({
  label,
  labelClass,
  textClass,
  leftTick,
  widthPercent,
}: {
  label: string;
  labelClass: string;
  textClass: string;
  /** The extra bracket shares the normal bracket's right tick, so the two meet edge to edge. */
  leftTick: boolean;
  widthPercent: number;
}) {
  return (
    <span
      className="flex h-full min-w-0 shrink-0 items-center overflow-hidden"
      style={{ width: `${widthPercent}%` }}
    >
      {leftTick && (
        <span aria-hidden className={cn("h-full border-l-2", BRACKET_LINE)} />
      )}
      <span
        aria-hidden
        className={cn("h-0 min-w-0 flex-1 border-t-2", BRACKET_LINE)}
      />
      <span
        className={cn(
          "shrink-0 px-1.5 whitespace-nowrap tabular-nums",
          textClass,
          labelClass,
        )}
      >
        {label}
      </span>
      <span
        aria-hidden
        className={cn("h-0 min-w-0 flex-1 border-t-2", BRACKET_LINE)}
      />
      <span aria-hidden className={cn("h-full border-r-2", BRACKET_LINE)} />
    </span>
  );
}

/**
 * One slow run: a bar of its run time, on one scale for every listed run, under two brackets
 * that meet edge to edge and cover the whole bar: "normal …" over the outlined part and,
 * larger, "extra …" over the coloured parts, each part labelled on the bar only where it fits.
 * A bracket label too long for its bracket moves to its own line above, left-aligned at the
 * bracket's start with a leader line down to it, so labels never overlap. Under the bar a key
 * names each part, largest first, in the bar's colours and patterns. The bar itself is hidden
 * from assistive technology; the labels and the key say what it draws.
 */
export function SlowRunBar({
  normalLabel,
  extraLabel,
  runScale,
  segments,
  keyParts,
  smallerParts,
}: {
  normalLabel: string;
  extraLabel: string;
  /** The run bar's length relative to the slowest listed run, 0 to 1. */
  runScale: number;
  /** The run's bar, "typical" (the time up to a normal run) first; shares are of the run time. */
  segments: readonly BarSegment[];
  /** The key under the bar, largest first. */
  keyParts: readonly SlowRunKeyPart[];
  /** The parts too small for the key, added up, or null. */
  smallerParts: SlowRunRow["smallerParts"];
}) {
  // A bar is never drawn narrower than a sliver.
  const scale = Math.max(runScale, 0.02);
  const normalShare =
    segments.find((segment) => segment.id === "typical")?.share ?? 0;
  const normalFit = labelFit(
    normalLabel,
    SMALL_LABEL_CHAR_PX,
    BRACKET_ENDS_PX,
    normalShare * scale,
  );
  const extraFit = labelFit(
    extraLabel,
    EXTRA_LABEL_CHAR_PX,
    BRACKET_ENDS_PX,
    (1 - normalShare) * scale,
  );
  return (
    <figure className="@container min-w-0">
      <div className={cn("h-6 items-stretch", normalFit.outside)}>
        <span
          className={cn(
            "flex items-center border-l-2 pl-1.5",
            BRACKET_LINE,
            NORMAL_TEXT,
          )}
        >
          {normalLabel}
        </span>
      </div>
      <div
        className={cn("relative min-h-6 items-stretch", extraFit.outside)}
        // Padding in percent is of the figure's width, the same base as the bar's width.
        style={{ paddingLeft: `${normalShare * scale * 100}%` }}
      >
        {/* The normal label's leader runs on past this line when both are on their own lines. */}
        <span
          aria-hidden
          className={cn(
            "absolute inset-y-0 left-0 border-l-2",
            BRACKET_LINE,
            normalFit.outside,
          )}
        />
        <span
          className={cn(
            "-ml-0.5 flex min-w-0 items-center border-l-2 pl-1.5",
            BRACKET_LINE,
            EXTRA_TEXT,
          )}
        >
          {extraLabel}
        </span>
      </div>
      <div
        className="flex h-6 items-center pb-1"
        style={{ width: `${scale * 100}%` }}
      >
        <Bracket
          label={normalLabel}
          labelClass={normalFit.inside}
          textClass={NORMAL_TEXT}
          leftTick
          widthPercent={normalShare * 100}
        />
        <Bracket
          label={extraLabel}
          labelClass={extraFit.inside}
          textClass={EXTRA_TEXT}
          leftTick={false}
          widthPercent={(1 - normalShare) * 100}
        />
      </div>
      <div
        aria-hidden
        className="flex h-8 gap-[2px] overflow-hidden rounded-md"
        style={{ width: `${scale * 100}%` }}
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
          const label = `${SHORT_LABEL[segment.id]} ${secondsInWords(segment.seconds)}`;
          const fit = labelFit(
            label,
            SMALL_LABEL_CHAR_PX,
            SEGMENT_PADDING_PX,
            segment.share * scale,
          );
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
              <span className={cn("truncate", fit.inside)}>{label}</span>
            </span>
          );
        })}
      </div>
      <figcaption className="flex flex-wrap gap-x-4 gap-y-1 pt-2.5 text-xs text-ink-muted">
        {keyParts.map((part) => (
          <span key={part.id} className="inline-flex items-center gap-1.5">
            <span
              aria-hidden
              className="size-2.5 shrink-0 rounded-[3px]"
              style={FILL[part.id]?.style}
            />
            {part.label}
            <span className="font-medium text-ink tabular-nums">
              {part.seconds}
            </span>
          </span>
        ))}
        {smallerParts && (
          <span className="inline-flex items-center gap-1.5">
            {/* The colours of the slivers it adds up, so every colour on the bar is in the key. */}
            <span aria-hidden className="inline-flex gap-0.5">
              {smallerParts.ids.map((id) => (
                <span
                  key={id}
                  className="size-2.5 shrink-0 rounded-[3px]"
                  style={FILL[id]?.style}
                />
              ))}
            </span>
            Other parts
            <span className="font-medium text-ink tabular-nums">
              {smallerParts.seconds}
            </span>
          </span>
        )}
      </figcaption>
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
