import type { LucideIcon } from "lucide-react";
import { TONE_DOT } from "@/components/ui/status-badge";
import type { StackTone } from "@/lib/admin-stack-health";
import type { Tone } from "@/lib/tone";
import { cn } from "@/lib/utils";

export const BADGE_TONE: Record<StackTone, Tone> = {
  ok: "success",
  bad: "danger",
  unknown: "caution",
  info: "info",
};

export const BUBBLE_TONE: Record<StackTone, string> = {
  ok: "bg-success-soft text-success",
  bad: "bg-danger-soft text-danger",
  unknown: "bg-caution-soft text-caution",
  info: "bg-info-soft text-info",
};

/** A round icon beside a name; it is decoration, the name is always written out. */
export function IconBubble({
  icon: Icon,
  className,
}: {
  icon: LucideIcon;
  className?: string;
}) {
  return (
    <span
      aria-hidden
      className={cn(
        "grid size-8 shrink-0 place-items-center rounded-xl",
        className ?? "glass-raised text-brand-ink",
      )}
    >
      <Icon className="size-[18px]" />
    </span>
  );
}

/** A status dot; a healthy one pulses (unless the person asked for less motion). */
export function StatusDot({ tone }: { tone: StackTone }) {
  const dot = TONE_DOT[BADGE_TONE[tone]];
  return (
    <span aria-hidden className="relative flex size-2.5 shrink-0">
      {tone === "ok" && (
        <span
          className={cn(
            "absolute inline-flex size-full rounded-full opacity-60 motion-safe:animate-ping",
            dot,
          )}
        />
      )}
      <span className={cn("relative inline-flex size-2.5 rounded-full", dot)} />
    </span>
  );
}
