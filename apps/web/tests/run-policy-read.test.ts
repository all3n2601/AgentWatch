import assert from "node:assert/strict";
import test from "node:test";
import type { PolicyResult } from "../lib/policy-api";
import type { PolicyControls, RunPolicyView } from "../lib/policy-api-schema";
import {
  MEMBER_CURRENT_POLICY_TEXT,
  readRunPolicy,
} from "../lib/run-policy-read";

const RUN_ID = "11111111-1111-4111-8111-111111111111";
const runResult = {
  ok: true,
  data: { applicable: false, versions: [] },
} as unknown as PolicyResult<RunPolicyView>;
const currentResult: PolicyResult<PolicyControls> = {
  ok: false,
  kind: "unavailable",
  message: "unavailable",
};

function recordingApi() {
  const calls: string[] = [];
  return {
    calls,
    api: {
      async runPolicy(runId: string) {
        calls.push(`run:${runId}`);
        return runResult;
      },
      async current() {
        calls.push("current");
        return currentResult;
      },
    },
  };
}

test("a member's poll reads only the run's own policy and never the admin-only current route", async () => {
  const { api, calls } = recordingApi();
  const read = await readRunPolicy(api, RUN_ID, { canReadCurrent: false });
  assert.deepEqual(calls, [`run:${RUN_ID}`]);
  assert.equal(read.run, runResult);
  assert.equal(read.current, null);
});

test("an admin's poll reads both the run's policy and the current policy", async () => {
  const { api, calls } = recordingApi();
  const read = await readRunPolicy(api, RUN_ID, { canReadCurrent: true });
  assert.deepEqual(calls.sort(), ["current", `run:${RUN_ID}`]);
  assert.equal(read.current, currentResult);
});

test("the member row says the current policy is not shown rather than unavailable", () => {
  assert.equal(MEMBER_CURRENT_POLICY_TEXT, "Not shown to enterprise accounts");
});
