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

/** Builds the theme from `read(tokenName)`, which returns a token's value or "". */
export function readChartTheme(
  read: (token: string) => string,
  reducedMotion: boolean,
  fontFamily = "system-ui, sans-serif",
): ChartTheme {
  const pick = (token: string, fallback: string) =>
    read(token).trim() || fallback;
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
  );
}
