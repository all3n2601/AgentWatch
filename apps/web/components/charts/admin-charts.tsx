"use client";

import { EChart } from "@/components/charts/echart";
import type { HourlyVolume } from "@/lib/admin-chart-data";
import {
  barsOption,
  donutOption,
  hourlyAreaOption,
  stackedBarsOption,
  stackedDonutOption,
  stepTimeOption,
  type BarsInput,
  type StackedBarsInput,
  type StepTimeInput,
  type DonutSlice,
} from "@/lib/admin-chart-options";

// Client wrappers that hand a chart its data. The page puts the same numbers in text beside each
// chart, so none is readable only by pointing at it.

export function BarsChart({
  label,
  height = 170,
  ...input
}: BarsInput & { label: string; height?: number | "fill" }) {
  return (
    <EChart data={input} build={barsOption} label={label} height={height} />
  );
}

export function DonutChart({
  label,
  slices,
  height = 170,
  stacked = false,
}: {
  label: string;
  slices: readonly DonutSlice[];
  height?: number | "fill";
  /** Put the legend under the ring, for a narrow, tall box. */
  stacked?: boolean;
}) {
  return (
    <EChart
      data={slices}
      build={stacked ? stackedDonutOption : donutOption}
      label={label}
      height={height}
    />
  );
}

export function HourlyChart({
  label,
  volume,
  height = 190,
}: {
  label: string;
  volume: HourlyVolume;
  height?: number | "fill";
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

export function StackedBarsChart({
  label,
  height = 140,
  ...input
}: StackedBarsInput & { label: string; height?: number | "fill" }) {
  return (
    <EChart
      data={input}
      build={stackedBarsOption}
      label={label}
      height={height}
    />
  );
}

export function StepTimeChart({
  label,
  height = 220,
  ...input
}: StepTimeInput & { label: string; height?: number | "fill" }) {
  return (
    <EChart data={input} build={stepTimeOption} label={label} height={height} />
  );
}
