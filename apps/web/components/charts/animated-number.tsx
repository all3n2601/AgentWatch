"use client";

import * as React from "react";
import { cn } from "@/lib/utils";

const DURATION_MS = 900;

/**
 * A figure that counts up from zero to `value` the first time it appears. The page is rendered
 * with the final figure, so what is read, copied, tested or seen without scripting is always the
 * real number; the count-up only plays when the browser allows motion. A figure that is not
 * measured (`value` null) shows a dash and never counts.
 */
export function AnimatedNumber({
  value,
  decimals = 0,
  unit,
  className,
}: {
  value: number | null;
  decimals?: number;
  /** Written after the number, outside the count ("%"). */
  unit?: string;
  className?: string;
}) {
  const ref = React.useRef<HTMLSpanElement>(null);
  const text = (n: number) =>
    n.toLocaleString("en-US", {
      minimumFractionDigits: decimals,
      maximumFractionDigits: decimals,
    });

  React.useEffect(() => {
    const element = ref.current;
    if (
      !element ||
      value === null ||
      window.matchMedia("(prefers-reduced-motion: reduce)").matches
    )
      return;
    let frame = 0;
    const started = performance.now();
    const tick = (now: number) => {
      const progress = Math.min(1, (now - started) / DURATION_MS);
      // Ease out: quick at first, settling on the real figure.
      const eased = 1 - Math.pow(1 - progress, 3);
      element.textContent = text(value * eased);
      if (progress < 1) frame = requestAnimationFrame(tick);
    };
    element.textContent = text(0);
    frame = requestAnimationFrame(tick);
    return () => {
      cancelAnimationFrame(frame);
      element.textContent = text(value);
    };
    // `text` only reads `decimals`, which is part of the dependencies.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value, decimals]);

  return (
    <span className={cn("tabular-nums", className)}>
      <span ref={ref}>{value === null ? "—" : text(value)}</span>
      {value !== null && unit}
    </span>
  );
}
