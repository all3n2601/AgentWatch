"use client";

import * as React from "react";
import type { EChartsCoreOption, EChartsType } from "echarts/core";
import { pageChartTheme, type ChartTheme } from "@/lib/chart-theme";
import { cn } from "@/lib/utils";

/**
 * An ECharts chart that draws `build(data, theme)`. ECharts is loaded on demand and drawn as SVG,
 * sized to its box, redrawn when the light or dark class changes, and disposed on unmount. It is
 * a picture only: `label` names it for assistive technology and every value it shows must also
 * be in a table or list beside it, so nothing is readable only by pointing at the chart.
 *
 * `build` must be a stable function (declare it at module level) and `data` a stable object,
 * because the chart is drawn again when either changes.
 */
export function EChart<Data>({
  data,
  build,
  label,
  height,
  className,
}: {
  data: Data;
  build: (data: Data, theme: ChartTheme) => EChartsCoreOption;
  label: string;
  /** Height in CSS pixels, or "fill" to take the height of the box it sits in. */
  height: number | "fill";
  className?: string;
}) {
  const box = React.useRef<HTMLDivElement>(null);

  React.useEffect(() => {
    const element = box.current;
    if (!element) return;
    let disposed = false;
    let chart: EChartsType | undefined;
    let sizeWatch: ResizeObserver | undefined;
    let themeWatch: MutationObserver | undefined;

    const draw = () => chart?.setOption(build(data, pageChartTheme()), true);
    import("./echarts-setup").then(({ echarts }) => {
      if (disposed) return;
      chart = echarts.init(element, undefined, { renderer: "svg" });
      draw();
      element.dataset.chartReady = "true";
      sizeWatch = new ResizeObserver(() => chart?.resize());
      sizeWatch.observe(element);
      themeWatch = new MutationObserver(draw);
      themeWatch.observe(document.documentElement, {
        attributes: true,
        attributeFilter: ["class"],
      });
    });

    return () => {
      disposed = true;
      delete element.dataset.chartReady;
      themeWatch?.disconnect();
      sizeWatch?.disconnect();
      chart?.dispose();
    };
  }, [data, build]);

  return (
    <div
      ref={box}
      role="img"
      aria-label={label}
      className={cn("w-full min-w-0", className)}
      style={{ height: height === "fill" ? "100%" : height }}
    />
  );
}
