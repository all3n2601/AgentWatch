// The colours a chart draws with, read from the page's CSS tokens (app/design-system.css and
// app/globals.css). The SVG renderer needs resolved colours, not `var(...)`, so the theme is
// read when a chart is drawn and again whenever the light or dark class changes.

export type ChartTheme = {
  ink: string;
  inkMuted: string;
  line: string;
  /** Tooltip and panel surface. */
  surface: string;
  /** Empty tracks and the low end of colour scales. */
  track: string;
  brand: string;
  success: string;
  warning: string;
  danger: string;
  info: string;
  /** Categorical series colours: emerald, sky, violet, amber, rose, slate. */
  series: readonly string[];
  /** The page's font stack: the SVG renderer measures text with a real font, not "inherit". */
  fontFamily: string;
  reducedMotion: boolean;
};

const SERIES_TOKENS = [
  "--series-emerald",
  "--series-sky",
  "--series-violet",
  "--series-amber",
  "--series-rose",
  "--series-slate",
] as const;

// Used only when a token cannot be read (a test, or a page without the stylesheet).
const FALLBACK = {
  ink: "#0f172a",
  inkMuted: "#475569",
  line: "#cbd5e1",
  surface: "#ffffff",
  track: "#e2e8f0",
  brand: "#15803d",
  success: "#16a34a",
  warning: "#d97706",
  danger: "#dc2626",
  info: "#0284c7",
  series: ["#059669", "#0284c7", "#7c3aed", "#d97706", "#e11d48", "#64748b"],
} as const;

/**
 * Builds the theme from `read(tokenName)`, which returns a token's value or "". `normalise` turns
 * any CSS colour into `#rrggbb` or `rgba(...)`, which the chart can blend and animate; a token
 * written as `oklch(...)` or `color-mix(...)` would otherwise break its gradients.
 */
export function readChartTheme(
  read: (token: string) => string,
  reducedMotion: boolean,
  fontFamily = "system-ui, sans-serif",
  normalise: (colour: string) => string = (colour) => colour,
): ChartTheme {
  const pick = (token: string, fallback: string) =>
    normalise(read(token).trim() || fallback);
  return {
    ink: pick("--color-ink", FALLBACK.ink),
    inkMuted: pick("--color-ink-muted", FALLBACK.inkMuted),
    line: pick("--color-line", FALLBACK.line),
    surface: pick("--color-glass-strong", FALLBACK.surface),
    track: pick("--color-bar-track", FALLBACK.track),
    brand: pick("--color-brand-strong", FALLBACK.brand),
    success: pick("--color-success-solid", FALLBACK.success),
    warning: pick("--color-warning-solid", FALLBACK.warning),
    danger: pick("--color-danger-solid", FALLBACK.danger),
    info: pick("--color-info-solid", FALLBACK.info),
    series: SERIES_TOKENS.map((token, index) =>
      pick(token, FALLBACK.series[index]),
    ),
    fontFamily,
    reducedMotion,
  };
}

/** The theme for the current page; call in the browser only. */
export function pageChartTheme(): ChartTheme {
  const style = getComputedStyle(document.documentElement);
  return readChartTheme(
    (token) => style.getPropertyValue(token),
    window.matchMedia("(prefers-reduced-motion: reduce)").matches,
    getComputedStyle(document.body).fontFamily || undefined,
    browserColour,
  );
}

let colourProbe: CanvasRenderingContext2D | null | undefined;
const PROBE_SENTINEL = "#fe01fe";

/**
 * The browser's own reading of a CSS colour, as `#rrggbb` or `rgba(...)`. A colour the browser
 * cannot read is returned unchanged rather than turned into black.
 */
function browserColour(colour: string): string {
  if (colourProbe === undefined)
    colourProbe = document.createElement("canvas").getContext("2d");
  if (!colourProbe) return colour;
  colourProbe.fillStyle = PROBE_SENTINEL;
  colourProbe.fillStyle = colour;
  const read = colourProbe.fillStyle;
  return read === PROBE_SENTINEL && colour.toLowerCase() !== PROBE_SENTINEL
    ? colour
    : read;
}

/** `colour` (`#rrggbb` or `rgb(a)(...)`) at `alpha` of its opacity; anything else is returned as is. */
export function withAlpha(colour: string, alpha: number): string {
  const hex = /^#([0-9a-f]{6})$/i.exec(colour);
  if (hex) {
    const n = parseInt(hex[1], 16);
    return `rgba(${n >> 16}, ${(n >> 8) & 255}, ${n & 255}, ${alpha})`;
  }
  const rgb =
    /^rgba?\(\s*([\d.]+)[,\s]+([\d.]+)[,\s]+([\d.]+)(?:[,\s/]+([\d.]+%?))?\s*\)$/i.exec(
      colour,
    );
  if (rgb) {
    const own =
      rgb[4] === undefined
        ? 1
        : rgb[4].endsWith("%")
          ? parseFloat(rgb[4]) / 100
          : parseFloat(rgb[4]);
    return `rgba(${rgb[1]}, ${rgb[2]}, ${rgb[3]}, ${Math.round(own * alpha * 1000) / 1000})`;
  }
  return colour;
}
