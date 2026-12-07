import type { APIRequestContext } from "@playwright/test";
import { z } from "zod";
import {
  AUTH_FIXTURE_API_PORT,
  requestLogEntrySchema,
} from "./fixture-control";
import { SEEDED_ENTERPRISE } from "./fixture-identity";
import type { AnalysisScript, FixtureRun } from "./fixture-control";
import {
  attributionItem,
  attributionRecord,
  attributionState,
  CONFIDENT_CPU,
  CONFIDENT_NONE,
  modelStatus,
  scored,
} from "./fixtures/attributions";
import { at, fixtureRun, newRunId, snapshot, stepEvent } from "./live-runs";
import type { AnalysisMode } from "./fixture-identity";

// Controls for the web-auth fixture API (the second instance of e2e/fixture-api.ts), used by
// auth.spec.ts, admin.spec.ts and auth-layout.spec.ts. Every account and token is synthetic.

export { SEEDED_ADMIN, SEEDED_ENTERPRISE } from "./fixture-identity";

// The local demo (e2e/demo.sh) seeds its own fixture worker, which is not the tests' one.
const CONTROL_URL =
  process.env.E2E_IDENTITY_CONTROL_URL ??
  `http://127.0.0.1:${AUTH_FIXTURE_API_PORT}/__control`;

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

/** A second enterprise the admin UI did not create; returns its id. */
export async function seedEnterprise(
  request: APIRequestContext,
  name: string,
  slug: string,
) {
  const response = await request.post(`${CONTROL_URL}/identity/enterprise`, {
    data: { name, slug },
  });
  if (!response.ok()) throw new Error(`Seeding enterprise ${name} failed`);
  return z.object({ enterprise_id: z.uuid() }).parse(await response.json())
    .enterprise_id;
}

/** Makes every session issued so far read as expired on its next use. */
export async function expireAllSessions(request: APIRequestContext) {
  const response = await request.post(
    `${CONTROL_URL}/identity/expire-sessions`,
  );
  if (!response.ok()) throw new Error("Expiring the sessions failed");
}

/**
 * Makes the next member key creation answer `409` with this detail, as the worker does when the
 * creator is deactivated (or the enterprise suspended) while the request is in flight.
 */
export async function refuseNextKeyCreation(
  request: APIRequestContext,
  detail: string,
) {
  const response = await request.post(
    `${CONTROL_URL}/identity/refuse-next-key`,
    { data: { detail } },
  );
  if (!response.ok()) throw new Error("Scripting the key refusal failed");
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

/** One finished step of a Home run; timings are the measured seconds the Home sums. */
export type HomeStep = {
  type?: "model_call" | "tool" | "retrieval" | "other";
  queueSeconds?: number;
  executionSeconds?: number;
};

export type HomeRunSpec = {
  /** The registration's model label; omitted or null is a run with no model recorded. */
  model?: string | null;
  /** History position (higher is newer); also seeds the run's creation time. */
  sequence: number;
  state?: string;
  steps?: HomeStep[];
  /**
   * Script this many promoted-model attribution rows for the run (a cpu_sandbox verdict for
   * even rows, none for odd). Omitted leaves the attributions route answering 503, as the
   * fixture does for any unscripted run.
   */
  attributionRows?: number;
};

/**
 * Registers a synthetic live run for the enterprise Home: a terminal run with finished steps
 * and, optionally, scripted attributions. Everything is test data, never recorded evidence.
 */
export async function registerHomeRun(
  request: APIRequestContext,
  enterpriseId: string | null,
  spec: HomeRunSpec,
) {
  const runId = newRunId();
  const state = spec.state ?? "completed";
  const steps = (spec.steps ?? []).map((step, index) =>
    stepEvent(`step-${index}`, 2, "completed", {
      runId,
      type: step.type ?? "tool",
      submitted: 0,
      started: step.queueSeconds ?? 0.5,
      finished: (step.queueSeconds ?? 0.5) + (step.executionSeconds ?? 1),
      second: index + 1,
    }),
  );
  const run: FixtureRun = {
    ...fixtureRun(runId, [snapshot(runId, { state, steps })], {
      sequence: spec.sequence,
      state,
      model: spec.model,
      createdAt: at(spec.sequence),
    }),
    ...(spec.attributionRows === undefined
      ? {}
      : {
          attributions: [
            attributionState(
              runId,
              Array.from({ length: spec.attributionRows }, (_, index) =>
                attributionItem(
                  index + 1,
                  attributionRecord(runId, `step-${index}`, {
                    verdict: index % 2 === 0 ? "cpu_sandbox" : "none",
                    model: scored(
                      index % 2 === 0 ? CONFIDENT_CPU : CONFIDENT_NONE,
                      {
                        state: "ready_promoted",
                      },
                    ),
                  }),
                ),
              ),
              { model: modelStatus("ready_promoted") },
            ),
          ],
        }),
  };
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

/** Makes the live run list answer 503 until the next reset (the worker's database is down). */
export async function takeAuthLiveListDown(request: APIRequestContext) {
  const response = await request.post(`${CONTROL_URL}/live-list-down`);
  if (!response.ok()) throw new Error("Taking the live run list down failed");
}

/** Makes the worker's `/readyz` answer 503 until the next reset (its database is unreachable). */
export async function takeAuthDatabaseDown(request: APIRequestContext) {
  const response = await request.post(`${CONTROL_URL}/database-down`);
  if (!response.ok())
    throw new Error("Taking the worker's database down failed");
}

/** Makes only the all-time run state counts answer 503; the run list keeps working. */
export async function takeAuthLiveCountsDown(request: APIRequestContext) {
  const response = await request.post(`${CONTROL_URL}/live-counts-down`);
  if (!response.ok()) throw new Error("Taking the live run counts down failed");
}

/** What the scripted worker's `/v1/admin/analysis/*` answers until the next reset. */
export async function setAnalysisMode(
  request: APIRequestContext,
  mode: AnalysisMode,
) {
  const response = await request.put(`${CONTROL_URL}/identity/analysis`, {
    data: { mode },
  });
  if (!response.ok())
    throw new Error(`Setting the analysis mode ${mode} failed`);
}

/** The audit actions recorded so far, oldest first. */
export async function auditActions(request: APIRequestContext) {
  const response = await request.get(`${CONTROL_URL}/identity/audit-actions`);
  return z.array(z.string()).parse(await response.json());
}

/**
 * Scripts what one run analysis answers for one scope (an enterprise id, "unassigned" or "all")
 * until the next reset; `status` other than 200 scripts a failure with `body` as its detail.
 */
export async function scriptAnalysis(
  request: APIRequestContext,
  script: AnalysisScript,
) {
  const response = await request.put(`${CONTROL_URL}/analysis`, {
    data: script,
  });
  if (!response.ok())
    throw new Error(`Scripting the ${script.kind} analysis failed`);
}

/** The paths of every request the auth web server made to this API since the last reset. */
export async function authFixtureRequestPaths(request: APIRequestContext) {
  const response = await request.get(`${CONTROL_URL}/requests`);
  if (!response.ok())
    throw new Error("Reading the auth fixture request log failed");
  return z
    .array(requestLogEntrySchema)
    .parse(await response.json())
    .map((entry) => entry.path);
}
