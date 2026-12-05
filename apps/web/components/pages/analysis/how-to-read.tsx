import type { ReactNode } from "react";

/** The one-line "How to read this" under each chart on the Analysis page. */
export function HowToRead({ children }: { children: ReactNode }) {
  return (
    <p className="max-w-[80ch] text-sm text-ink-muted">
      <span className="font-medium text-ink">How to read this:</span> {children}
    </p>
  );
}
