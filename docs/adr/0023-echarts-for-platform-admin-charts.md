# 0023: Apache ECharts draws the platform-admin charts

Date: December 6, 2026. Status: accepted by the repository owner for the platform-admin pages;
first charts built on the Overview.

**Context.** The platform-admin pages (`apps/web`) need richer charts than the hand-built
SVG and CSS ones: stacked and heatmap charts with tooltips, scales that adapt, and later time
series with projection bands. The web app already depends on Recharts (enterprise pages) and
has hand-built admin charts (Server load, Customer health) with keyboard readouts.

**Decision.** Add `echarts` (6.x) and use it for the new platform-admin charts only.

- Only the parts in use are registered (`echarts/core`, bar, heatmap, line and pie charts, grid,
  legend, mark area, tooltip, visual map and the SVG renderer) in
  `components/charts/echarts-setup.ts`, which the `EChart` component loads on demand in the
  browser, so no page pays for it before a chart is drawn.
- Charts are SVG, sized to their container, redrawn when the light or dark class changes and
  drawn without animation under `prefers-reduced-motion`. Colours come from the design tokens
  (`lib/chart-theme.ts`); the SVG renderer needs resolved colours, so they are read in the browser.
- Each chart is a pure option builder in `lib/admin-chart-options.ts`, tested without a browser.
- A chart is a picture (`role="img"` with a label). Every value it plots is also in a table under
  "Show the numbers", so nothing is readable only by pointing at it. ECharts offers no keyboard
  readout equivalent to the existing Server load charts, so those are **not** replaced.

**Consequences.** Two chart libraries (Recharts, ECharts) now ship in `apps/web`; ECharts is
confined to admin pages and loaded lazily. Migrating the enterprise pages or the keyboard-readout
admin charts to ECharts is not part of this decision and would need its own review of keyboard and
screen-reader access. Only measured data is plotted; no chart fills a gap with an estimate unless
the page labels it as one.
