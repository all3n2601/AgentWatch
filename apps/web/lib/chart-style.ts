import { withAlpha, type ChartTheme } from "./chart-theme";

// The look shared by every platform-admin chart: soft gradients, rounded marks, faint dashed
// grid lines, a frosted tooltip and a short staggered entrance. Everything is a function of the
// theme, so light, dark and reduced motion follow the page.

/** A top-to-bottom fade from `colour` to a paler version of itself. */
export function fade(colour: string, bottomAlpha = 0.55) {
  return {
    type: "linear" as const,
    x: 0,
    y: 0,
    x2: 0,
    y2: 1,
    colorStops: [
      { offset: 0, color: colour },
      { offset: 1, color: withAlpha(colour, bottomAlpha) },
    ],
  };
}

/** A fade from `colour` at the bar's end back to a paler version at its base, for horizontal bars. */
export function fadeAcross(colour: string, endAlpha = 0.55) {
  return {
    type: "linear" as const,
    x: 1,
    y: 0,
    x2: 0,
    y2: 0,
    colorStops: [
      { offset: 0, color: colour },
      { offset: 1, color: withAlpha(colour, endAlpha) },
    ],
  };
}

/** The glow a mark takes on when pointed at. */
export const glow = (colour: string) => ({
  shadowBlur: 14,
  shadowColor: withAlpha(colour, 0.45),
  shadowOffsetY: 3,
});

/** Entrance timing: each mark rises in a beat after the one before it. */
export function entrance(t: ChartTheme, stepMs = 45) {
  return t.reducedMotion
    ? { animation: false }
    : {
        animation: true,
        animationDuration: 850,
        animationEasing: "cubicOut" as const,
        animationDelay: (index: number) => index * stepMs,
        animationDurationUpdate: 350,
        animationEasingUpdate: "cubicOut" as const,
      };
}

/** A frosted tooltip that matches the glass panels. */
export function tooltipStyle(t: ChartTheme) {
  return {
    confine: true,
    backgroundColor: withAlpha(t.surface, 0.92),
    borderColor: t.line,
    borderWidth: 1,
    padding: [8, 12],
    textStyle: { color: t.ink, fontSize: 12 },
    extraCssText:
      "backdrop-filter: blur(14px); border-radius: 12px; box-shadow: 0 12px 32px rgba(15, 23, 42, 0.14);",
  };
}

/** A category axis with no line and no ticks, just quiet labels. */
export function quietCategoryAxis(t: ChartTheme, data: readonly string[]) {
  return {
    type: "category" as const,
    data,
    axisLine: { lineStyle: { color: withAlpha(t.line, 0.8) } },
    axisTick: { show: false },
    axisLabel: { color: t.inkMuted, fontSize: 11, margin: 10 },
  };
}

/** A value axis whose grid is faint dashes, with no axis line. */
export function quietValueAxis(t: ChartTheme) {
  return {
    type: "value" as const,
    minInterval: 1,
    axisLine: { show: false },
    axisTick: { show: false },
    axisLabel: { color: t.inkMuted, fontSize: 11 },
    splitLine: {
      lineStyle: { color: withAlpha(t.line, 0.7), type: "dashed" as const },
    },
  };
}

/** The legend: small round dots, quiet text. */
export function pillLegend(t: ChartTheme) {
  return {
    top: 0,
    left: 0,
    itemGap: 18,
    icon: "circle",
    itemWidth: 8,
    itemHeight: 8,
    textStyle: { color: t.inkMuted, fontSize: 12 },
  };
}
