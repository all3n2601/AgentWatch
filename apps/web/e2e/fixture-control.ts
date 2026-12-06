import type { APIRequestContext } from "@playwright/test";
import { z } from "zod";

// Shared by the fixture API (e2e/fixture-api.ts) and the browser tests, which register
// synthetic runs and step them through scripted states.

export const FIXTURE_API_PORT = 8199;
export const WEB_PORT = 3199;
// The sign-in and admin specs run their own fixture API and web server (web auth `required`),
// so the specs above, which run with web auth off, share no state or port with them.
// 3198 and 8198 belong to the local demo (e2e/demo.sh); the suite must not take them over.
export const AUTH_FIXTURE_API_PORT = 8197;
export const AUTH_WEB_PORT = 3197;
const CONTROL_URL = `http://127.0.0.1:${FIXTURE_API_PORT}/__control`;

const savedRecord = z.looseObject({ sequence: z.number().int() });
/** A scripted attributions response (B03): a page whose rows the fixture pages by cursor. */
const attributionStateSchema = z.union([
  z.object({
    page: z.looseObject({
      run_id: z.uuid(),
      model: z.looseObject({}),
      attributions: z.array(z.looseObject({ sequence: z.number().int() })),
    }),
  }),
  z.object({
    status: z.number().int().min(400).max(599),
    body: z.unknown().optional(),
  }),
]);
export type AttributionState = z.infer<typeof attributionStateSchema>;

export const fixtureRunSchema = z.object({
  summary: z.looseObject({ run_id: z.uuid(), sequence: z.number().int() }),
  /** Served in order; a test advances to the next state explicitly. */
  states: z
    .array(
      z.union([
        z.object({
          snapshot: z.looseObject({ records: z.array(savedRecord) }),
          delayMs: z.number().int().nonnegative().optional(),
        }),
        z.object({
          status: z.number().int().min(400).max(599),
          body: z.unknown().optional(),
          delayMs: z.number().int().nonnegative().optional(),
        }),
      ]),
    )
    .min(1),
  /**
   * Attributions states, advanced separately from the run's states. Without them the
   * attributions route answers 503, so a test never sees rows it did not script.
   */
  attributions: z.array(attributionStateSchema).min(1).optional(),
});
export type FixtureRun = z.infer<typeof fixtureRunSchema>;

/** A saved run as GET /v1/runs/{id} returns it; `result` is validated by the web app. */
export const savedRunSchema = z.object({
  run_id: z.uuid(),
  kind: z.enum(["coding", "cpu"]),
  result: z.looseObject({ run_id: z.uuid() }),
  created_at: z.iso.datetime({ offset: true }),
  sequence: z.number().int().positive(),
});
export type SavedRun = z.infer<typeof savedRunSchema>;
export type FixtureState = FixtureRun["states"][number];

/** One request the web server made to the fixture API (see `requestLog` there). */
export const requestLogEntrySchema = z.object({
  method: z.string(),
  path: z.string(),
  query: z.string(),
  /** The fixture API's wall time when the request arrived. */
  atMs: z.number(),
});
export type RequestLogEntry = z.infer<typeof requestLogEntrySchema>;

/** Every request the web server made to the fixture API since the last reset. */
export async function fixtureRequests(
  request: APIRequestContext,
): Promise<RequestLogEntry[]> {
  const response = await request.get(`${CONTROL_URL}/requests`);
  if (!response.ok()) throw new Error("Reading the fixture request log failed");
  return z.array(requestLogEntrySchema).parse(await response.json());
}

/** Snapshot reads of one live run (not its attributions), from the request log. */
export async function snapshotRequests(
  request: APIRequestContext,
  runId: string,
) {
  return (await fixtureRequests(request)).filter(
    (entry) => entry.path === `/v1/live/runs/${runId}`,
  );
}

export async function resetFixtureApi(request: APIRequestContext) {
  const response = await request.post(`${CONTROL_URL}/reset`);
  if (!response.ok()) throw new Error("Fixture API reset failed");
}

export async function registerRun(
  request: APIRequestContext,
  fixture: FixtureRun,
) {
  const response = await request.put(
    `${CONTROL_URL}/runs/${fixture.summary.run_id}`,
    { data: fixture },
  );
  if (!response.ok())
    throw new Error(`Registering ${fixture.summary.run_id} failed`);
}

/** Moves a run to its next scripted state; the last state then repeats. */
export async function advanceRun(request: APIRequestContext, runId: string) {
  const response = await request.post(`${CONTROL_URL}/runs/${runId}/advance`);
  if (!response.ok()) throw new Error(`Advancing ${runId} failed`);
}

/** The `after` cursor of every answered read of a run, in order. */
export async function runReads(
  request: APIRequestContext,
  runId: string,
): Promise<number[]> {
  const response = await request.get(`${CONTROL_URL}/runs/${runId}/reads`);
  return z.array(z.number()).parse(await response.json());
}

export async function registerSavedRun(
  request: APIRequestContext,
  saved: SavedRun,
) {
  const response = await request.put(
    `${CONTROL_URL}/saved-runs/${saved.run_id}`,
    {
      data: saved,
    },
  );
  if (!response.ok())
    throw new Error(`Registering saved ${saved.run_id} failed`);
}

/** Makes saved history answer 503 until the next reset. */
export async function takeSavedHistoryDown(request: APIRequestContext) {
  const response = await request.post(`${CONTROL_URL}/saved-history-down`);
  if (!response.ok()) throw new Error("Taking saved history down failed");
}

/** Brings saved history back after `takeSavedHistoryDown`. */
export async function restoreSavedHistory(request: APIRequestContext) {
  const response = await request.post(`${CONTROL_URL}/saved-history-up`);
  if (!response.ok()) throw new Error("Restoring saved history failed");
}

/** Makes the live run list answer 503 until the next reset or `restoreLiveList`. */
export async function takeLiveListDown(request: APIRequestContext) {
  const response = await request.post(`${CONTROL_URL}/live-list-down`);
  if (!response.ok()) throw new Error("Taking the live run list down failed");
}

/** Brings the live run list back after `takeLiveListDown`. */
export async function restoreLiveList(request: APIRequestContext) {
  const response = await request.post(`${CONTROL_URL}/live-list-up`);
  if (!response.ok()) throw new Error("Restoring the live run list failed");
}

/** Moves a run's attributions to their next scripted state; the last state then repeats. */
export async function advanceAttributions(
  request: APIRequestContext,
  runId: string,
) {
  const response = await request.post(
    `${CONTROL_URL}/runs/${runId}/advance-attributions`,
  );
  if (!response.ok())
    throw new Error(`Advancing attributions of ${runId} failed`);
}

/** The `after` cursor of every answered attributions read of a run, in order. */
export async function attributionReads(
  request: APIRequestContext,
  runId: string,
): Promise<number[]> {
  const response = await request.get(
    `${CONTROL_URL}/runs/${runId}/attribution-reads`,
  );
  return z.array(z.number()).parse(await response.json());
}

/**
 * One scripted run analysis answer (`PUT /__control/analysis`): what `GET
 * /v1/live/analysis/<kind>` answers for one scope key (fixture-identity.ts `scopeKey`) and, for
 * paths, one `task` and `model_server` query. A status other than 200 scripts a failure.
 */
export const analysisScriptSchema = z.object({
  kind: z.enum(["slow-runs", "paths"]),
  scope: z.string(),
  task: z.string().nullable().default(null),
  model_server: z.string().nullable().default(null),
  status: z.number().int().default(200),
  body: z.unknown(),
});
export type AnalysisScript = z.input<typeof analysisScriptSchema>;
