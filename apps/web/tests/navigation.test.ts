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

test("a platform admin sees every workspace page and the Admin area", () => {
  assert.deepEqual([...labels("platform_admin")].sort(), [
    "Admin",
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

test("the Admin item points at the admin area and the role list is not leaked into items", () => {
  const admin = navigationFor("platform_admin").find(
    (item) => item.label === "Admin",
  );
  assert.equal(admin?.href, ADMIN_PATHS.admin);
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

test("with web auth off the Admin item is left out but every other page stays", () => {
  const off = navigationFor("platform_admin", "off").map((item) => item.label);
  assert.ok(!off.includes("Admin"));
  assert.deepEqual(
    off.sort(),
    labels("platform_admin")
      .filter((label) => label !== "Admin")
      .sort(),
  );
  // A member's list is the same in both modes.
  assert.deepEqual(
    navigationFor("enterprise_member", "off").map((item) => item.label),
    labels("enterprise_member"),
  );
});

test("the Analysis item opens the analysis page for both roles", () => {
  for (const role of ["platform_admin", "enterprise_member"] as const)
    assert.equal(
      navigationFor(role).find((item) => item.label === "Analysis")?.href,
      SECTION_PATHS.analysis,
    );
});
