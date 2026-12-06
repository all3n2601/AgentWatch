"use client";

import type { Route } from "next";
import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { usePreferences } from "@/components/shell/use-preferences";
import { cn } from "@/lib/utils";

export interface NavRailItem {
  href: Route;
  label: string;
  /**
   * A rendered icon element (`<House />`), not a component: the rail is a
   * client component and server layouts can only pass it serializable props.
   */
  icon: ReactNode;
  /** Pinned to the rail's foot (settings, help). */
  placement?: "main" | "footer";
  /** Listed under a labelled heading after the workspace pages. */
  group?: "admin";
  /** Active only on `href` itself (and `alsoActiveUnder`), not on every page below it. */
  exact?: boolean;
  /** Other path prefixes that also mark this item active. */
  alsoActiveUnder?: readonly string[];
}

const GROUP_LABELS = { admin: "Admin" } as const;

function under(pathname: string, prefix: string) {
  return pathname === prefix || pathname.startsWith(`${prefix}/`);
}

function isActive(pathname: string, item: NavRailItem) {
  if (item.href === "/") return pathname === "/";
  const alsoUnder = (item.alsoActiveUnder ?? []).some((prefix) =>
    under(pathname, prefix),
  );
  if (item.exact) return pathname === item.href || alsoUnder;
  return under(pathname, item.href) || alsoUnder;
}

function RailLink({
  item,
  active,
  expanded,
}: {
  item: NavRailItem;
  active: boolean;
  expanded: boolean;
}) {
  return (
    <Link
      href={item.href}
      aria-current={active ? "page" : undefined}
      // Collapsed, the label is hidden from md up, so it is also the native tooltip there.
      title={expanded ? undefined : item.label}
      className={cn(
        "relative flex shrink-0 items-center rounded-2xl text-sm font-medium text-ink transition-colors outline-none hover:bg-glass-strong",
        "focus-visible:ring-[3px] focus-visible:ring-brand/40",
        // Narrow screens: a grid cell with a small label under the icon.
        "min-h-11 w-full flex-col justify-center gap-0.5 px-1 py-1.5 text-center text-[11px] leading-tight",
        "md:h-11 md:min-h-0 md:flex-row md:gap-3 md:py-0 md:text-left md:text-sm md:leading-normal md:whitespace-nowrap",
        expanded
          ? "md:justify-start md:px-3"
          : "md:w-11 md:justify-center md:px-0",
        active &&
          "border border-success-line bg-brand-soft text-brand-ink shadow-glow hover:bg-brand-soft",
      )}
    >
      <span aria-hidden className="shrink-0 [&_svg]:size-5">
        {item.icon}
      </span>
      {/* The label is always the accessible name; collapsed, it is hidden from md up. */}
      <span className={cn("max-w-full", !expanded && "md:sr-only")}>
        {item.label}
      </span>
    </Link>
  );
}

/**
 * The workspace sidebar. The workspace layout renders it once, so it keeps its
 * place and size on every page and only the active item changes. It lists
 * every page. "Collapsed" (Settings → Sidebar) shows icons only from md up; on
 * narrow screens it is a grid of five columns under the header, each item a
 * small label under its icon, so every page stays in view without scrolling.
 */
export function NavRail({
  items,
  className,
}: {
  items: readonly NavRailItem[];
  className?: string;
}) {
  const pathname = usePathname();
  const { preferences } = usePreferences();
  const expanded = preferences.sidebar === "expanded";
  const main = items.filter(
    (item) => item.placement !== "footer" && !item.group,
  );
  const admin = items.filter(
    (item) => item.placement !== "footer" && item.group === "admin",
  );
  const footer = items.filter((item) => item.placement === "footer");
  const renderItem = (item: NavRailItem, first?: boolean) => (
    <li
      key={item.href}
      className={cn(first && "md:mt-auto md:border-t md:border-line md:pt-1.5")}
    >
      <RailLink
        item={item}
        active={isActive(pathname, item)}
        expanded={expanded}
      />
    </li>
  );
  return (
    <nav
      aria-label="Main navigation"
      className={cn(
        "glass-panel rounded-3xl p-1.5 md:flex md:flex-col md:overflow-y-auto md:py-3",
        expanded && "md:w-48",
        className,
      )}
    >
      {/* One list, so the footer item fills the next grid cell on narrow screens. */}
      <ul className="grid grid-cols-5 gap-1 md:flex md:flex-1 md:flex-col md:gap-1.5">
        {main.map((item) => renderItem(item))}
        {admin.length > 0 && (
          <li
            className={cn(
              "col-span-5 mt-1 border-t border-line pt-1.5 md:mt-1.5",
              !expanded && "md:text-center",
            )}
          >
            <p
              className={cn(
                "px-2 text-[11px] font-semibold tracking-wide text-ink-subtle uppercase",
                !expanded && "md:sr-only",
              )}
            >
              {GROUP_LABELS.admin}
            </p>
          </li>
        )}
        {admin.map((item) => renderItem(item))}
        {footer.map((item, index) => renderItem(item, index === 0))}
      </ul>
    </nav>
  );
}
