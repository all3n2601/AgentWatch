import type { PolicyResult } from "./policy-api";
import type { PolicyControls, RunPolicyView } from "./policy-api-schema";

/**
 * The "Current policy" row for an enterprise account. The worker's current-policy route is
 * platform-admin only (it shows the operator's policy history), so a member's run page does not
 * ask for it; the run's own policy route stays readable and is shown as usual.
 */
export const MEMBER_CURRENT_POLICY_TEXT = "Not shown to enterprise accounts";

type RunPolicyReader = {
  runPolicy(
    runId: string,
    signal?: AbortSignal,
  ): Promise<PolicyResult<RunPolicyView>>;
  current(signal?: AbortSignal): Promise<PolicyResult<PolicyControls>>;
};

/**
 * One poll of a run's policy panel. The admin-only current policy is requested only when
 * `canReadCurrent` is true; otherwise it is `null` and no request is made, so a member's run
 * page does not poll a route that can only answer 403.
 */
export async function readRunPolicy(
  api: RunPolicyReader,
  runId: string,
  { canReadCurrent, signal }: { canReadCurrent: boolean; signal?: AbortSignal },
): Promise<{
  run: PolicyResult<RunPolicyView>;
  current: PolicyResult<PolicyControls> | null;
}> {
  const [run, current] = await Promise.all([
    api.runPolicy(runId, signal),
    canReadCurrent ? api.current(signal) : Promise.resolve(null),
  ]);
  return { run, current };
}
