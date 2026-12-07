import type { ReactNode } from "react";
import { AnimatedNumber } from "@/components/charts/animated-number";
import type { RailTone } from "@/lib/live-home-rail";
import { cn } from "@/lib/utils";

const TONE_BAR: Record<RailTone, string> = {
  success: "bg-success-solid",
  danger: "bg-danger-solid",
  warning: "bg-warning-solid",
  info: "bg-info-solid",
  neutral: "bg-line",
};

/**
 * One headline figure: an icon, the figure counting up, its label and a line saying what it
 * counts. A coloured edge carries the tone; the words carry the meaning, so colour never does
 * it alone. A figure that is not measured shows a dash and the reason in the hint.
 */
export function KpiTile({
  icon,
  label,
  value,
  unit,
  decimals,
  hint,
  tone,
  delay = 0,
}: {
  icon: ReactNode;
  label: string;
  value: number | null;
  unit?: string;
  decimals?: number;
  hint: string;
  tone: RailTone;
  /** Milliseconds before the tile rises into place, so a row of tiles arrives one by one. */
  delay?: number;
}) {
  return (
    <div
      className="aw-rise glass-panel relative min-w-0 overflow-hidden rounded-2xl p-3"
      style={{ "--aw-rise-delay": `${delay}ms` } as React.CSSProperties}
    >
      <span
        aria-hidden
        className={cn("absolute inset-y-0 left-0 w-1", TONE_BAR[tone])}
      />
      <div className="flex items-center gap-2 text-ink-muted">
        <span
          aria-hidden
          className="grid size-7 place-items-center rounded-lg bg-glass-inset text-brand-ink [&_svg]:size-4"
        >
          {icon}
        </span>
        <p className="text-xs font-medium">{label}</p>
      </div>
      <p className="mt-1.5 text-2xl font-semibold tracking-tight text-ink">
        <AnimatedNumber value={value} unit={unit} decimals={decimals} />
      </p>
      <p className="mt-0.5 text-[12px] leading-snug text-ink-muted">{hint}</p>
    </div>
  );
}
