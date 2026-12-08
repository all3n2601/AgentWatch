import type { ReactElement } from "react";

// One glyph per station, drawn on a 28-unit grid with a 2-unit stroke so they sit with the
// brand mark. Decorative: the station's name is always written next to it.

const common = {
  viewBox: "0 0 28 28",
  fill: "none",
  stroke: "currentColor",
  strokeWidth: 2,
  strokeLinecap: "round",
  strokeLinejoin: "round",
  "aria-hidden": true,
  focusable: false,
} as const;

export type StationKey = "gateway" | "model" | "retrieval" | "cpu";

export const STATION_ICONS: Record<StationKey, ReactElement> = {
  gateway: (
    <svg {...common}>
      <path d="M5 24V12a9 9 0 0 1 18 0v12" />
      <path d="M11 24v-7a3 3 0 0 1 6 0v7" />
      <path d="M14 3v2" />
    </svg>
  ),
  model: (
    <svg {...common}>
      <circle cx="6" cy="8" r="2.5" />
      <circle cx="6" cy="20" r="2.5" />
      <circle cx="14" cy="14" r="2.5" />
      <circle cx="22" cy="8" r="2.5" />
      <circle cx="22" cy="20" r="2.5" />
      <path d="M8.2 9.2 11.8 12.8M8.2 18.8l3.6-3.6M16.2 12.8l3.6-3.6M16.2 15.2l3.6 3.6" />
    </svg>
  ),
  retrieval: (
    <svg {...common}>
      <path d="M5 5h4v18H5zM11 8h4v15h-4z" />
      <path d="m17.5 7.5 3.8-1 4 15-3.8 1z" />
    </svg>
  ),
  cpu: (
    <svg {...common}>
      <rect x="7" y="7" width="14" height="14" rx="2" />
      <rect x="11" y="11" width="6" height="6" rx="1" />
      <path d="M11 3v4M17 3v4M11 21v4M17 21v4M3 11h4M3 17h4M21 11h4M21 17h4" />
    </svg>
  ),
};
