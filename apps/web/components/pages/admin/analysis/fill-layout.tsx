import { cn } from "@/lib/utils";

/**
 * A small block on top and a panel below that takes the rest of the height. On a screen that
 * fits the page to the window the panel scrolls inside itself; on a smaller one the two simply
 * follow each other and the page scrolls. The panel must itself be a `fill` panel.
 */
export function FillStack({
  top,
  children,
  className,
}: {
  top: React.ReactNode;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <div
      className={cn(
        "space-y-4 fit:flex fit:h-full fit:min-h-0 fit:flex-col fit:gap-3 fit:space-y-0",
        className,
      )}
    >
      <div className="fit:shrink-0">{top}</div>
      <div className="min-w-0 fit:min-h-0 fit:flex-1">{children}</div>
    </div>
  );
}

/** Panels side by side that each fill the height and scroll inside themselves. */
export function FillColumns({
  columns = 2,
  sidebar,
  top,
  children,
  className,
}: {
  columns?: 2 | 3;
  /** A narrow column on the left (a chart) beside one wide panel; replaces the equal columns. */
  sidebar?: React.ReactNode;
  /** A block above the columns (a row of figures); it keeps its own height. */
  top?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <div
      className={cn(
        "space-y-4 fit:flex fit:h-full fit:min-h-0 fit:flex-col fit:gap-3 fit:space-y-0",
        className,
      )}
    >
      {top && <div className="fit:shrink-0">{top}</div>}
      <div
        className={cn(
          "grid grid-cols-1 items-stretch gap-4 fit:min-h-0 fit:flex-1",
          sidebar
            ? "xl:grid-cols-[19rem_minmax(0,1fr)]"
            : columns === 2
              ? "xl:grid-cols-2"
              : "xl:grid-cols-3",
        )}
      >
        {sidebar}
        {children}
      </div>
    </div>
  );
}
