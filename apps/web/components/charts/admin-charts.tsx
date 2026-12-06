"use client";

import { EChart } from "@/components/charts/echart";
import type { HourlyVolume } from "@/lib/admin-chart-data";
import {
  barsOption,
  donutOption,
  hourlyAreaOption,
  type BarsInput,
  type DonutSlice,
} from "@/lib/admin-chart-options";

// Client wrappers that hand a chart its data. The page puts the same numbers in text beside each
// chart, so none is readable only by pointing at it.

export function BarsChart({
  label,
  height = 170,
  ...input
}: BarsInput & { label: string; height?: number }) {
  return (
    <EChart data={input} build={barsOption} label={label} height={height} />
  );
}

export function DonutChart({
  label,
  slices,
  height = 170,
}: {
  label: string;
  slices: readonly DonutSlice[];
  height?: number;
}) {
  return (
    <EChart data={slices} build={donutOption} label={label} height={height} />
  );
}

export function HourlyChart({
  label,
  volume,
  height = 190,
}: {
  label: string;
  volume: HourlyVolume;
  height?: number;
}) {
  return (
    <EChart
      data={volume}
      build={hourlyAreaOption}
      label={label}
      height={height}
    />
  );
}
