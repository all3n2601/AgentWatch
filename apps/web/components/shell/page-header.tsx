import * as React from "react";
import { InfoTip } from "@/components/ui/info-tip";
import { cn } from "@/lib/utils";

/**
 * Page title block. `scope` states what the numbers on the page cover
 * ("598 runs · 5,603 measured steps · steps-v1.3"); every page names its scope.
 * `info` holds how the page gets its data ("Counts are read when the page loads"): it sits in
 * an info tooltip at the end of the last subtitle line, so the subtitle stays one line.
 */
export function PageHeader({
  title,
  description,
  scope,
  info,
  actions,
  compact = false,
  className,
}: {
  title: React.ReactNode;
  description?: React.ReactNode;
  scope?: React.ReactNode;
  info?: React.ReactNode;
  actions?: React.ReactNode;
  /** A smaller title and subtitle, for the dense admin list pages. */
  compact?: boolean;
  className?: string;
}) {
  const infoTip = info ? (
    <InfoTip label="About this page" className="ml-1">
      {info}
    </InfoTip>
  ) : null;
  return (
    <div
      data-slot="page-header"
      className={cn(
        "flex flex-wrap items-end justify-between gap-4",
        className,
      )}
    >
      <div className="min-w-0">
        <h1
          data-slot="page-title"
          className={cn(
            "leading-tight font-bold tracking-tight text-ink",
            compact ? "text-2xl" : "text-[1.75rem] sm:text-4xl",
          )}
        >
          {title}
        </h1>
        {description && (
          <p
            data-slot="page-subtitle"
            className={cn(
              "mt-1 text-ink-muted",
              compact ? "text-sm" : "text-base sm:text-lg",
            )}
          >
            {description}
            {!scope && infoTip}
          </p>
        )}
        {scope && (
          <p
            data-slot="page-subtitle"
            className={cn(
              "mt-1 text-ink-muted tabular-nums",
              compact ? "text-sm" : "text-base sm:text-lg",
            )}
          >
            {scope}
            {infoTip}
          </p>
        )}
        {!description && !scope && infoTip}
      </div>
      {actions && (
        <div className="flex flex-wrap items-center gap-2">{actions}</div>
      )}
    </div>
  );
}
