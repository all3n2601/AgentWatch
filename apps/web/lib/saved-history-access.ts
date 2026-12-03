import type { DashboardData } from "./experiment-schema";
import type { Role } from "./identity-api";

// Saved run history (`/v1/runs`) and the local artifact files are the project's own research
// evidence, owned by no enterprise. The worker refuses them to enterprise members, and the
// web server must not fall back to reading the same data from disk on a member's behalf.

export function canReadSavedHistory(role: Role): boolean {
  return role === "platform_admin";
}

/** What a member's pages receive in place of saved history: no runs, and why. */
export function noSavedHistory(): DashboardData {
  return {
    experiments: [],
    source: "restricted",
    warnings: [
      "Saved research runs are not available to enterprise accounts. Your recorded runs appear on Home and on the Runs and Live pages.",
    ],
    loadedAt: new Date().toISOString(),
  };
}
