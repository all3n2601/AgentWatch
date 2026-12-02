import type { APIRequestContext } from "@playwright/test";
import { z } from "zod";
import { AUTH_FIXTURE_API_PORT } from "./fixture-control";
import { SEEDED_ENTERPRISE } from "./fixture-identity";
import { fixtureRun, newRunId, snapshot, stepEvent } from "./live-runs";

// Controls for the web-auth fixture API (the second instance of e2e/fixture-api.ts), used by
// auth.spec.ts, admin.spec.ts and auth-layout.spec.ts. Every account and token is synthetic.

export { SEEDED_ADMIN, SEEDED_ENTERPRISE } from "./fixture-identity";

const CONTROL_URL = `http://127.0.0.1:${AUTH_FIXTURE_API_PORT}/__control`;

const inviteSchema = z.object({
  token: z.string(),
  email: z.string(),
  expires_at: z.string(),
});

/** Back to one admin and one active enterprise, with no runs, keys, invites or sessions. */
export async function resetAuthFixture(request: APIRequestContext) {
  const response = await request.post(`${CONTROL_URL}/reset`);
  if (!response.ok()) throw new Error("Auth fixture API reset failed");
}

/** An invite the admin UI did not create, as a link path the page accepts. */
export async function seedInvite(
  request: APIRequestContext,
  email: string,
  enterpriseId: string = SEEDED_ENTERPRISE.enterpriseId,
) {
  const response = await request.post(`${CONTROL_URL}/identity/invite`, {
    data: { email, enterprise_id: enterpriseId },
  });
  if (!response.ok()) throw new Error(`Seeding an invite for ${email} failed`);
  const invite = inviteSchema.parse(await response.json());
  return `/accept-invite?token=${encodeURIComponent(invite.token)}`;
}

/** Makes every session issued so far read as expired on its next use. */
export async function expireAllSessions(request: APIRequestContext) {
  const response = await request.post(
    `${CONTROL_URL}/identity/expire-sessions`,
  );
  if (!response.ok()) throw new Error("Expiring the sessions failed");
}

/** Registers one synthetic live run owned by an enterprise (null leaves it unassigned). */
export async function registerEnterpriseRun(
  request: APIRequestContext,
  enterpriseId: string | null,
  sequence = 1,
) {
  const runId = newRunId();
  const queued = stepEvent("tool-1", 0, "queued", { runId, second: 0 });
  const run = fixtureRun(runId, [snapshot(runId, { records: [queued] })], {
    sequence,
  });
  const registered = await request.put(`${CONTROL_URL}/runs/${runId}`, {
    data: run,
  });
  if (!registered.ok()) throw new Error(`Registering run ${runId} failed`);
  const owned = await request.put(
    `${CONTROL_URL}/identity/run-enterprise/${runId}`,
    { data: { enterprise_id: enterpriseId } },
  );
  if (!owned.ok()) throw new Error(`Assigning run ${runId} failed`);
  return runId;
}

/** The audit actions recorded so far, oldest first. */
export async function auditActions(request: APIRequestContext) {
  const response = await request.get(`${CONTROL_URL}/identity/audit-actions`);
  return z.array(z.string()).parse(await response.json());
}
