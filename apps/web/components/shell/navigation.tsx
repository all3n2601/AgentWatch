import {
  ChartBarStacked,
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
import type { WebAuthMode } from "@/lib/web-auth";
import { ADMIN_PATHS, SECTION_PATHS } from "@/lib/routes";

const ADMIN_ONLY = ["platform_admin"] as const satisfies readonly Role[];
const EVERYONE = [
  "platform_admin",
  "enterprise_member",
] as const satisfies readonly Role[];

type RoleNavItem = NavRailItem & {
  roles: readonly Role[];
  /** The page reads the worker's identity routes, which need a real sign-in. */
  needsSignIn?: true;
};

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
    href: SECTION_PATHS.analysis,
    label: "Analysis",
    icon: <ChartBarStacked />,
    roles: EVERYONE,
  },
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
    needsSignIn: true,
  },
  {
    href: SECTION_PATHS.settings,
    label: "Settings",
    icon: <Settings />,
    placement: "footer",
    roles: EVERYONE,
  },
];

/**
 * The sidebar items a user of `role` may open. With web auth `off` there is no account, so the
 * Admin area (which needs a real platform-admin sign-in) is left out.
 */
export function navigationFor(
  role: Role,
  webAuth: WebAuthMode = "required",
): NavRailItem[] {
  return WORKSPACE_ITEMS.filter(
    (item) =>
      item.roles.includes(role) && !(item.needsSignIn && webAuth === "off"),
  ).map((item) => ({
    href: item.href,
    label: item.label,
    icon: item.icon,
    ...(item.placement && { placement: item.placement }),
  }));
}
