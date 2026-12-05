import type { Metadata } from "next";
import type { ReactNode } from "react";
import { ThemeToggle } from "@/components/theme-toggle";

// Invite and reset links carry their token in the URL, so these pages send no Referer to
// anything they link or load. next.config.ts sets the same policy as a response header.
export const metadata: Metadata = {
  referrer: "no-referrer",
  robots: { index: false, follow: false },
};

/** Sign-in pages stand alone: no workspace navigation, just the card on the canvas. */
export default function AuthLayout({ children }: { children: ReactNode }) {
  return (
    <div className="aw-canvas relative flex min-h-dvh flex-col overflow-hidden">
      <TraceBackdrop />
      <div className="relative z-10 flex justify-end px-4 pt-4 sm:px-6">
        <ThemeToggle
          compact
          className="glass-raised flex size-11 items-center justify-center rounded-full border-line bg-glass-strong text-ink"
        />
      </div>
      <main
        id="main"
        className="relative z-10 flex flex-1 items-center justify-center px-4 py-8 sm:px-6"
      >
        {children}
      </main>
    </div>
  );
}

/**
 * One faint trace across the page, the product's own mark drawn long: solid where work
 * happens, hatched where it waits (the design system's convention). Decorative only.
 */
function TraceBackdrop() {
  return (
    <svg
      aria-hidden
      focusable="false"
      viewBox="0 0 1200 200"
      preserveAspectRatio="none"
      className="pointer-events-none absolute inset-x-0 bottom-0 h-40 w-full text-brand opacity-25 sm:h-56"
    >
      <path
        d="M0 120 C60 120 70 40 130 40 S210 170 280 170 S350 70 420 70 S500 140 560 140"
        fill="none"
        stroke="currentColor"
        strokeWidth="3"
        strokeLinecap="round"
        vectorEffect="non-scaling-stroke"
      />
      <path
        d="M560 140 C640 140 700 110 780 110 S900 150 980 150 S1120 90 1200 90"
        fill="none"
        stroke="currentColor"
        strokeWidth="3"
        strokeLinecap="round"
        strokeDasharray="2 9"
        vectorEffect="non-scaling-stroke"
      />
    </svg>
  );
}
