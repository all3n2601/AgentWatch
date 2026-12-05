import { guardedRoute } from "@/lib/route-guard";
import { createSdkWheelHandler } from "@/lib/sdk-wheel-core";
import { readConfiguredSdkWheel } from "@/lib/sdk-wheel";
export const dynamic = "force-dynamic";

/**
 * The Python SDK wheel as a download, for any signed-in member or platform admin. The file is
 * whatever the build manifest in `AGENTWATCH_SDK_DIR` names; the request chooses nothing. The
 * wheel is hashed against that manifest on every request and refused with 503 JSON on a mismatch,
 * so a damaged or half-replaced file is never served.
 */
export const GET = guardedRoute(
  "session",
  createSdkWheelHandler(readConfiguredSdkWheel),
);
