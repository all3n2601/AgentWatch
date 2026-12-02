import { Ban } from "lucide-react";
import { unavailableText } from "@/lib/live-home-view";
import type { Unavailable } from "@/lib/live-overview";
import { cn } from "@/lib/utils";

/**
 * A figure the recorded runs cannot supply: its name and why, as muted text. It is never a
 * bar, a zero or a dash, so a missing reading cannot be mistaken for a measured one.
 */
export function UnavailableRow({
  label,
  reading,
  className,
}: {
  /** Omitted when a heading directly above already names the figure. */
  label?: string;
  reading: Unavailable;
  className?: string;
}) {
  return (
    <div
      className={cn(
        "flex min-w-0 items-start gap-2 rounded-xl border border-dashed border-line px-3 py-2 text-sm text-ink-muted",
        className,
      )}
    >
      <Ban className="mt-0.5 size-4 shrink-0" aria-hidden />
      <div className="min-w-0">
        {label && <p className="font-medium text-ink">{label}</p>}
        <p className="break-words">{unavailableText(reading)}</p>
      </div>
    </div>
  );
}
