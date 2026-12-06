import assert from "node:assert/strict";
import test from "node:test";
import { navigationFor } from "../components/shell/navigation";
import { ADMIN_PATHS, SECTION_PATHS } from "../lib/routes";

const labels = (role: Parameters<typeof navigationFor>[0]) =>
  navigationFor(role).map((item) => item.label);

test("a member sees exactly Home, Runs, Analysis, Live, Compare and Settings", () => {
  assert.deepEqual([...labels("enterprise_member")].sort(), [
    "Analysis",
    "Compare",
    "Home",
    "Live",
    "Runs",
    "Settings",
  ]);
});

const ADMIN_LABELS = [
  "Overview",
  "Enterprises",
  "Users",
  "SDK keys",
  "Data quality",
  "Controls",
  "Health",
  "Audit log",
];

test("a signed-in platform admin sees the admin pages, in order, and Settings", () => {
  const items = navigationFor("platform_admin");
  assert.deepEqual(
    items.filter((item) => item.group === "admin").map((i) => i.label),
    ADMIN_LABELS,
  );
  assert.deepEqual(
    items.filter((item) => !item.group && !item.placement),
    [],
  );
  assert.deepEqual(
    items.filter((item) => item.placement === "footer").map((i) => i.label),
    ["Settings"],
  );
});

test("no admin-only page is linked from a member's navigation", () => {
  const hrefs = navigationFor("enterprise_member").map(
    (item) => item.href as string,
  );
  for (const hidden of [
    SECTION_PATHS.controls,
    SECTION_PATHS.experiments,
    SECTION_PATHS.quality,
    ADMIN_PATHS.admin,
  ])
    assert.ok(!hrefs.includes(hidden), hidden);
});

test("the Admin group lists each admin page once, and Enterprises stays active under its own pages only", () => {
  const admin = navigationFor("platform_admin").filter(
    (item) => item.group === "admin",
  );
  assert.deepEqual(
    admin.map((item) => item.href),
    [
      ADMIN_PATHS.overview,
      ADMIN_PATHS.admin,
      ADMIN_PATHS.users,
      ADMIN_PATHS.keys,
      SECTION_PATHS.quality,
      SECTION_PATHS.controls,
      ADMIN_PATHS.health,
      ADMIN_PATHS.audit,
    ],
  );
  const enterprises = admin.find((item) => item.label === "Enterprises");
  assert.equal(enterprises?.exact, true);
  assert.deepEqual(enterprises?.alsoActiveUnder, ["/admin/enterprises"]);
  assert.deepEqual(
    admin.find((item) => item.label === "Health")?.alsoActiveUnder,
    [ADMIN_PATHS.load],
  );
  for (const item of navigationFor("platform_admin"))
    assert.ok(!("roles" in item));
});

test("Settings stays at the foot of the rail for both roles", () => {
  for (const role of ["platform_admin", "enterprise_member"] as const)
    assert.equal(
      navigationFor(role).find((item) => item.label === "Settings")?.placement,
      "footer",
    );
});

test("with web auth off the sign-in admin pages and the Admin group are left out", () => {
  const off = navigationFor("platform_admin", "off");
  const labelsOff = off.map((item) => item.label);
  assert.ok(off.every((item) => !item.group));
  for (const label of [
    "Overview",
    "Enterprises",
    "Users",
    "SDK keys",
    "Health",
    "Audit log",
  ])
    assert.ok(!labelsOff.includes(label), label);
  // Data quality and Controls need no sign-in, so they stay among the workspace pages.
  assert.deepEqual([...labelsOff].sort(), [
    "Analysis",
    "Compare",
    "Controls",
    "Data quality",
    "Experiments",
    "Home",
    "Live",
    "Runs",
    "Settings",
  ]);
  // A member's list is the same in both modes.
  assert.deepEqual(
    navigationFor("enterprise_member", "off").map((item) => item.label),
    labels("enterprise_member"),
  );
});

test("the Analysis item opens the analysis page for a member and, with web auth off, for the admin", () => {
  for (const [role, webAuth] of [
    ["enterprise_member", "required"],
    ["platform_admin", "off"],
  ] as const)
    assert.equal(
      navigationFor(role, webAuth).find((item) => item.label === "Analysis")
        ?.href,
      SECTION_PATHS.analysis,
    );
});
