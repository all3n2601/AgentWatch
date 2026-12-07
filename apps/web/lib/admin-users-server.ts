import "server-only";
import { loadAdminUsersWith } from "./admin-users-data";
import { sessionIdentityApi } from "./identity-server";

/** Every user, read as the signed-in admin (the worker enforces the role too). */
export const loadAdminUsers = () => loadAdminUsersWith(sessionIdentityApi());
