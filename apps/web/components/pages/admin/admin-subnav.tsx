import Link from "next/link";
import { ADMIN_PATHS, SECTION_PATHS } from "@/lib/routes";
import { cn } from "@/lib/utils";

const ITEMS = [
  { id: "overview", label: "Overview", href: ADMIN_PATHS.overview },
  { id: "enterprises", label: "Enterprises", href: ADMIN_PATHS.admin },
  { id: "users", label: "Users", href: ADMIN_PATHS.users },
  { id: "keys", label: "SDK keys", href: ADMIN_PATHS.keys },
  // These two are the workspace's own pages, listed here so the admin area reaches them; they
  // are never the current admin page, so `current` cannot name them.
  { id: "quality", label: "Data quality", href: SECTION_PATHS.quality },
  { id: "controls", label: "Controls", href: SECTION_PATHS.controls },
  { id: "health", label: "Customer health", href: ADMIN_PATHS.health },
  { id: "load", label: "Server load", href: ADMIN_PATHS.load },
  { id: "audit", label: "Audit log", href: ADMIN_PATHS.audit },
] as const;

export type AdminSection = Exclude<
  (typeof ITEMS)[number]["id"],
  "quality" | "controls"
>;

/** Links between the admin area's top-level pages; `current` marks the open one. */
export function AdminSubnav({ current }: { current: AdminSection }) {
  return (
    <nav aria-label="Admin sections">
      <ul className="flex flex-wrap gap-2">
        {ITEMS.map((item) => (
          <li key={item.id}>
            <Link
              href={item.href}
              aria-current={item.id === current ? "page" : undefined}
              className={cn(
                "inline-flex h-11 items-center rounded-full border px-5 text-sm font-medium",
                item.id === current
                  ? "border-success-line bg-brand-soft text-brand-ink"
                  : "glass-raised text-ink hover:bg-glass",
              )}
            >
              {item.label}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}
