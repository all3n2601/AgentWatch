import "server-only";
import { SERVER_LOAD_DAYS } from "./admin-analysis-schema";
import {
  loadAdminOverviewWith,
  loadAuditPageWith,
  loadCustomerHealthWith,
  loadEnterpriseKeysWith,
  loadEnterpriseProfileWith,
  loadEnterpriseListWith,
  loadEnterpriseRunsWith,
  loadEnterpriseUsersWith,
  loadEnterpriseWith,
  loadServerLoadWith,
} from "./admin-data";
import { serverLiveApi } from "./experiments";
import { sessionIdentityApi } from "./identity-server";

// The admin pages' loaders bound to the signed-in admin's session. Every call carries the
// session as the bearer (`workerFetch`), so the worker enforces the platform-admin role too.

export const loadEnterpriseList = () =>
  loadEnterpriseListWith(sessionIdentityApi());
export const loadEnterprise = (enterpriseId: string) =>
  loadEnterpriseWith(sessionIdentityApi(), enterpriseId);
export const loadEnterpriseUsers = (enterpriseId: string) =>
  loadEnterpriseUsersWith(sessionIdentityApi(), enterpriseId);
export const loadEnterpriseProfile = (enterpriseId: string) =>
  loadEnterpriseProfileWith(sessionIdentityApi(), enterpriseId);
export const loadEnterpriseKeys = (enterpriseId: string) =>
  loadEnterpriseKeysWith(sessionIdentityApi(), enterpriseId);
/** Live runs of one enterprise, newest first (`/v1/live/runs?enterprise=`). */
export const loadEnterpriseRuns = (enterpriseId: string) =>
  loadEnterpriseRunsWith(serverLiveApi(enterpriseId));
export const loadAuditPage = (
  rawBefore: string | readonly string[] | undefined,
) => loadAuditPageWith(sessionIdentityApi(), rawBefore);
export const loadCustomerHealth = () =>
  loadCustomerHealthWith(sessionIdentityApi());
export const loadServerLoad = () =>
  loadServerLoadWith(sessionIdentityApi(), SERVER_LOAD_DAYS);
export const loadAdminOverview = () =>
  loadAdminOverviewWith(sessionIdentityApi());
