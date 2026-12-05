import * as React from "react";
import { BrandMark } from "@/components/shell/brand-mark";
import { GlassPanel } from "@/components/ui/glass-panel";
import { cn } from "@/lib/utils";

/**
 * The glass card every sign-in page sits in: the AgentWatch mark, one heading and a short line
 * saying what the page does. `footer` holds the way out (another page, or help).
 */
export function AuthCard({
  title,
  description,
  footer,
  children,
  className,
}: {
  title: string;
  description: React.ReactNode;
  footer?: React.ReactNode;
  children?: React.ReactNode;
  className?: string;
}) {
  const headingId = React.useId();
  return (
    <GlassPanel
      as="section"
      padding="lg"
      aria-labelledby={headingId}
      className={cn("w-full max-w-md", className)}
    >
      <div className="mb-6 flex items-center gap-3">
        <BrandMark className="size-10" />
        <span className="text-lg font-semibold tracking-tight text-ink">
          AgentWatch
        </span>
      </div>
      <h1
        id={headingId}
        className="text-2xl font-semibold tracking-tight text-ink"
      >
        {title}
      </h1>
      <p className="mt-1.5 mb-6 text-sm text-ink-muted">{description}</p>
      {children}
      {footer && (
        <div className="mt-6 border-t border-line pt-4 text-sm text-ink-muted">
          {footer}
        </div>
      )}
    </GlassPanel>
  );
}
