import "server-only";
import type { EnterpriseChoice } from "./enterprise-scope";
import { apiUrl } from "./worker-fetch-core";
import { createIdentityApi } from "./identity-api";
import { workerFetch } from "./worker-fetch";

/** Long enough for a healthy worker, short enough not to stall every page when it is down. */
const ENTERPRISE_LIST_TIMEOUT_MS = 3_000;

/**
 * The enterprises a platform admin can filter by, for the Runs and Live selector; null when
 * the list cannot be read (the selector then offers only All and Unassigned, and says so).
 * Plain serializable fields only: the summaries' counts stay on the server.
 */
export async function loadEnterpriseChoices(): Promise<
  EnterpriseChoice[] | null
> {
  const result = await createIdentityApi(apiUrl(), workerFetch, {
    timeoutMs: ENTERPRISE_LIST_TIMEOUT_MS,
  }).listEnterprises();
  if (!result.ok) return null;
  return result.data.enterprises.map(({ enterprise_id, name, status }) => ({
    enterprise_id,
    name,
    status,
  }));
}
