import "server-only";
import type { Loaded } from "./admin-data";
import { loadAdminKeysWith } from "./admin-keys-data";
import { adminKeysView, type AdminKeysView } from "./admin-keys-view";
import { sessionIdentityApi } from "./identity-server";

/**
 * Every SDK key on the platform as the signed-in platform admin sees it, judged against the
 * time of this read. The clock is read here, on the server, so the browser renders the same
 * relative times and stale flags the server did.
 */
export async function loadAdminKeysView(): Promise<Loaded<AdminKeysView>> {
  const result = await loadAdminKeysWith(sessionIdentityApi());
  return result.status === "ok"
    ? {
        status: "ok",
        data: adminKeysView(result.data, new Date().toISOString()),
      }
    : result;
}
