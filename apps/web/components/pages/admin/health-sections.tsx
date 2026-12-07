import Link from "next/link";
import { Building2, Server } from "lucide-react";
import { ADMIN_PATHS } from "@/lib/routes";
import { cn } from "@/lib/utils";

const SECTIONS = [
  {
    id: "enterprises",
    label: "Enterprises",
    href: ADMIN_PATHS.health,
    icon: Building2,
  },
  { id: "stack", label: "Our stack", href: ADMIN_PATHS.load, icon: Server },
] as const;

export type HealthSection = (typeof SECTIONS)[number]["id"];

/**
 * The two halves of the Health page: how the enterprises are doing, and how our own stack is
 * running. They are two routes, so these are links; the current one is marked for assistive
 * technology as well as underlined.
 */
export function HealthSections({ current }: { current: HealthSection }) {
  return (
    <nav
      aria-label="Health sections"
      className="flex gap-1 border-b border-line"
    >
      {SECTIONS.map((section) => (
        <Link
          key={section.id}
          href={section.href}
          aria-current={section.id === current ? "page" : undefined}
          className={cn(
            "relative inline-flex h-10 items-center gap-2 px-3 text-sm text-ink-muted outline-none hover:text-ink focus-visible:ring-[3px] focus-visible:ring-brand/40",
            section.id === current &&
              "font-semibold text-ink after:absolute after:inset-x-0 after:bottom-0 after:h-0.5 after:bg-brand-strong",
          )}
        >
          <section.icon className="size-4" aria-hidden />
          {section.label}
        </Link>
      ))}
    </nav>
  );
}
