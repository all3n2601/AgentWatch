# Admission overhead

Status: O06 measurement, merged 2026-11-23 (#104) as `admission-overhead-v1` and measured on
the GPU laptop ([project checklist](project-checklist.md)). `admission-overhead-v2` (2026-11-25)
paces both conditions the same way; see [Versions](#versions).

The [optimization contract](optimization-contract.md) gates admission overhead: the median
wall-time increase with unchanged limits must be at most `max_median_admission_overhead` (5%),
measured separately from instrumentation. Runner-process admission
([ADR 0010](adr/0010-runner-process-admission-limits.md)) adds, around every model request, a
permit from the admission controller and a policy watcher polling the policy service.

## Protocol `admission-overhead-v2`

`make agent-admission-overhead ADMISSION_ARGS="--model-backend vllm"` (the live API must be
running, since admission reads its policy) sends the runner's first model request for one task
(default `fix-mean-empty`) to the real model server, as `sampling-overhead` does:

1. 3 warm-up requests, discarded.
2. 30 `admission_off` and 30 `admission_on` requests, alternating, so drift affects both.
   - `admission_off`: the request alone, as a `--no-policy` run sends it.
   - `admission_on`: a policy watcher polling the policy service and an inference permit
     acquired before and released after the request, under the active policy. In a run the
     watcher has been polling since the run began, so a request starts at an arbitrary point
     of the poll cycle. To reproduce that, each `admission_on` request starts its own watcher,
     waits an untimed, uniformly random phase of one poll interval (from a recorded seed,
     `poll_phase_seed`), then starts the timer; the watcher stops after the timer. Each
     measurement records `poll_phase_seconds` and `polls_during_request`, and the report counts
     `requests_overlapping_a_poll`.
   - Both conditions are paced alike: every timed request, `admission_off` too, follows an
     untimed pause drawn from the same seeded uniform distribution over one poll interval, and
     each measurement records it as `untimed_pause_seconds`. Idle time before the timer never
     differs by condition. Warm-ups are not paced.
3. The active policy is read once before the first request and once after the last. A
   version change at any point fails the measurement: limits must stay unchanged.

No resource sampling or live delivery runs in either condition. The report,
`.data/admission-overhead/<task>-<UTC time>-<id>/admission-overhead.json`, keeps the per-request wall
times and server durations, the policy version and limits, whether the limit was enforced, every
admission record, each watcher's summary and the poll interval. A failed or interrupted
measurement is saved with its status and error.

For O06, measure with the policy the experiment's candidates use set on this runner's model
server (for example `inference_requests` 1 on vLLM): with sequential requests the limit is
enforced but never binds, so the permit path a limited run takes is the one timed.

## Versions

| Version | Change |
|---|---|
| `admission-overhead-v1` (2026-11-22, #104) | Paused only before `admission_on` requests, so idle time before the timer differed by condition (found on #109). Its verdicts stay judgeable as history but never judge the optimization gates. |
| `admission-overhead-v2` (2026-11-25) | Pauses before every timed request in both conditions, from the same seeded distribution. |

## Verdict

`make overhead-verdict ATTEMPTS="a/admission-overhead.json b/admission-overhead.json"
HOST_LABEL=<label> ACCEPTANCE_PROTOCOL=instrumentation-overhead-acceptance-v1` judges the
attempts with the
[instrumentation overhead protocol's](instrumentation-overhead-protocol.md) rule:
- two completed attempts that agree;
- 30 pairs per attempt;
- a baseline coefficient of variation of at most 15%;
- a paired bootstrap interval compared with the budget.

The budget here is the contract's `max_median_admission_overhead`, not the instrumentation
budget; each verdict group records the budget it was judged against (`budget`). Attempts are
grouped by their admission settings too: the policy's limits, the service they name, whether
the inference limit was enforced, and the poll interval. Attempts under different settings
measure different admission paths, so they never form one verdict. In the report, `admission_off` fills the "uninstrumented" side of each pair and
`admission_on` the "instrumented" side. The optimization gates read that verdict for the
experiment's model.

## Known limitations

- Requests are sequential, so a permit never waits: this measures the cost of admission, not
  queueing under contention, which is what the optimization experiment compares.
- Polling cost is sampled, as in a run: a request includes a poll only when one falls inside
  it. With requests shorter than the poll interval (the A07 GPU requests took 0.28–0.37 s
  against the default 1 s poll), most `admission_on` requests include none;
  `requests_overlapping_a_poll` shows how many did.
- The verdict report's top-level `protocol` names the shared acceptance rule
  (`instrumentation-overhead-acceptance-v1`); which budget applied is per group.
- One task, one model and one host per attempt; the verdict describes that setup only.
- The order is fixed: `admission_off` runs first in every pair, in v1 and v2, and is not
  counterbalanced. v2 removes the pause asymmetry but not a position effect, so a residual
  effect of running second is not separated from admission's cost. If running second is
  systematically faster, the measurement understates admission overhead. A negative median
  therefore reads as "no measurable overhead", never as a speed-up. Counterbalancing needs a
  verdict change too (`overhead_verdict` pairs index 2k with 2k+1 as baseline then treated),
  and the A07 protocols share the same fixed order, so it is one follow-up for both.
