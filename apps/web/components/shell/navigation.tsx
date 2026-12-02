import {
  FlaskConical,
  Gauge,
  GitCompareArrows,
  House,
  Play,
  RadioTower,
  Settings,
  ShieldCheck,
  UserCog,
} from "lucide-react";
import type { NavRailItem } from "@/components/shell/nav-rail";
import type { Role } from "@/lib/identity-api";
import { ADMIN_PATHS, SECTION_PATHS } from "@/lib/routes";

const ADMIN_ONLY = ["platform_admin"] as const satisfies readonly Role[];
const EVERYONE = [
  "platform_admin",
  "enterprise_member",
] as const satisfies readonly Role[];

type RoleNavItem = NavRailItem & { roles: readonly Role[] };

/**
 * Every page of the workspace, in the order of the diagnosis workflow
 * (docs/ui-redesign-plan.md section 3), with the roles that may open it. Hiding an item is a
 * convenience only: each admin page and API route also refuses a member on the server.
 */
const WORKSPACE_ITEMS: RoleNavItem[] = [
  {
    href: SECTION_PATHS.overview,
    label: "Home",
    icon: <House />,
    roles: EVERYONE,
  },
  { href: SECTION_PATHS.runs, label: "Runs", icon: <Play />, roles: EVERYONE },
  {
    href: SECTION_PATHS.experiments,
    label: "Experiments",
    icon: <FlaskConical />,
    roles: ADMIN_ONLY,
  },
  {
    href: SECTION_PATHS.compare,
    label: "Compare",
    icon: <GitCompareArrows />,
    roles: EVERYONE,
  },
  {
    href: SECTION_PATHS.quality,
    label: "Data quality",
    icon: <ShieldCheck />,
    roles: ADMIN_ONLY,
  },
  {
    href: SECTION_PATHS.live,
    label: "Live",
    icon: <RadioTower />,
    roles: EVERYONE,
  },
  {
    href: SECTION_PATHS.controls,
    label: "Controls",
    icon: <Gauge />,
    roles: ADMIN_ONLY,
  },
  {
    href: ADMIN_PATHS.admin,
    label: "Admin",
    icon: <UserCog />,
    roles: ADMIN_ONLY,
  },
  {
    href: SECTION_PATHS.settings,
    label: "Settings",
    icon: <Settings />,
    placement: "footer",
    roles: EVERYONE,
  },
];

/** The sidebar items a signed-in user of `role` may open. */
export function navigationFor(role: Role): NavRailItem[] {
  return WORKSPACE_ITEMS.filter((item) => item.roles.includes(role)).map(
    (item) => ({
      href: item.href,
      label: item.label,
      icon: item.icon,
      ...(item.placement && { placement: item.placement }),
    }),
  );
}
