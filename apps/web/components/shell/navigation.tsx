import {
  Building2,
  ChartBarStacked,
  FlaskConical,
  Gauge,
  GitCompareArrows,
  HeartPulse,
  House,
  KeyRound,
  LayoutDashboard,
  Play,
  RadioTower,
  ScrollText,
  Settings,
  ShieldCheck,
  Users,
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
  /**
   * A workspace page that the sidebar lists under "Admin" once there is a real sign-in. With web
   * auth off there is no Admin area, so it stays among the workspace pages.
   */
  adminWhenSignedIn?: true;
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
    adminWhenSignedIn: true,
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
    adminWhenSignedIn: true,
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
 * The platform admin's pages, in the order they are listed under "Admin" in the sidebar. Data
 * quality and Controls (workspace pages) join this group, between SDK keys and Health, when there
 * is a real sign-in. A signed-in admin's sidebar is this group alone (plus Settings); the
 * workspace pages are the enterprise members' sidebar.
 */
const ADMIN_ITEMS: RoleNavItem[] = [
  {
    href: ADMIN_PATHS.overview,
    label: "Overview",
    icon: <LayoutDashboard />,
    roles: ADMIN_ONLY,
    needsSignIn: true,
  },
  {
    // `/admin` is the enterprise list; the page of one enterprise lives under it.
    href: ADMIN_PATHS.admin,
    label: "Enterprises",
    icon: <Building2 />,
    roles: ADMIN_ONLY,
    needsSignIn: true,
    exact: true,
    alsoActiveUnder: ["/admin/enterprises"],
  },
  {
    href: ADMIN_PATHS.users,
    label: "Users",
    icon: <Users />,
    roles: ADMIN_ONLY,
    needsSignIn: true,
  },
  {
    href: ADMIN_PATHS.keys,
    label: "SDK keys",
    icon: <KeyRound />,
    roles: ADMIN_ONLY,
    needsSignIn: true,
  },
  {
    // The enterprises half and the stack half (Server load) of Health are one entry.
    href: ADMIN_PATHS.health,
    label: "Health",
    icon: <HeartPulse />,
    roles: ADMIN_ONLY,
    needsSignIn: true,
    alsoActiveUnder: [ADMIN_PATHS.load],
  },
  {
    href: ADMIN_PATHS.audit,
    label: "Audit log",
    icon: <ScrollText />,
    roles: ADMIN_ONLY,
    needsSignIn: true,
  },
];

/**
 * The sidebar items a user of `role` may open. With web auth `off` there is no account, so the
 * Admin area (which needs a real platform-admin sign-in) is left out and the workspace pages stay.
 */
export function navigationFor(
  role: Role,
  webAuth: WebAuthMode = "required",
): NavRailItem[] {
  const allowed = (item: RoleNavItem) =>
    item.roles.includes(role) && !(item.needsSignIn && webAuth === "off");
  const grouped = (item: RoleNavItem) =>
    Boolean(item.adminWhenSignedIn) && webAuth !== "off";
  const toItem = (
    { href, label, icon, placement, exact, alsoActiveUnder }: RoleNavItem,
    group?: "admin",
  ): NavRailItem => ({
    href,
    label,
    icon,
    ...(placement && { placement }),
    ...(exact && { exact }),
    ...(alsoActiveUnder && { alsoActiveUnder }),
    ...(group && { group }),
  });
  const workspace = WORKSPACE_ITEMS.filter(allowed);
  const main = workspace.filter((item) => !grouped(item) && !item.placement);
  const footer = workspace.filter((item) => !grouped(item) && item.placement);
  const moved = workspace.filter(grouped);
  const quality = moved.find((item) => item.href === SECTION_PATHS.quality);
  const controls = moved.find((item) => item.href === SECTION_PATHS.controls);
  // Overview, Enterprises, Users, SDK keys, then the two workspace pages, then Health and the log.
  const admin = ADMIN_ITEMS.filter(allowed);
  const adminOrder = [
    ...admin.slice(0, 4),
    ...[quality, controls].filter((item): item is RoleNavItem => !!item),
    ...admin.slice(4),
  ];
  return [
    ...(admin.length > 0 ? [] : main).map((item) => toItem(item)),
    ...adminOrder.map((item) => toItem(item, "admin")),
    ...footer.map((item) => toItem(item)),
  ];
}
