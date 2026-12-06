# Real-run check of the step-features-v5 pair: result, 2026-12-06

The one session of the [declaration](declaration.md), run after the pair identity commit
(`f3f65c8`) and the latency session.

**Result: FAIL.** Criteria (a) and (b) pass; criterion (c) fails. Under the declaration, overall
PASS needs all three, so the pair does not meet this pre-promotion requirement. Nothing was rerun
or re-tuned, and no threshold changed.

## Session

| | Value |
| --- | --- |
| Code | clean WSL clone at `f3f65c86c010249c7ec4627045d4d91db321c6d5`, `agent-runner-v8` |
| Runs | 15:04:03Z to 15:37:01Z, 12 rounds (no time cap reached; 161 s to 178 s per round), 324 runs: 108 per condition, 12 per task and condition |
| Worker | `127.0.0.1:8094`, open auth, dedicated database `agentwatch_record_v8` (kept), serving the declared pair as `ready_not_promoted` |
| Model server | GPU Ollama `qwen3:1.7b` (`agentwatch-ollama-1`), cgroup reader on; vLLM not running |
| Host check | PASS at 15:03:57Z (first try); the Windows Settings app had been closed after the latency session |
| Exit codes | 96 exit 0 and 12 exit 1 in each condition (the 12 are `fix-slug-case`, which the model failed in every run); no exit 5, no injector failure |
| Delivery | 0 rejected records, 0 worker `409`/`422` responses, 0 backfilled events (every run is `agent-runner-v8`) |
| `result.json` | SHA-256 `8dbd9aa92ed41aaf57f25afcfd7a0bbcdaf8cbe17eb7b7a44c814e741acd5112` |
| `index.csv` | SHA-256 `30ba7d1358b51cd8ca29438edc97bf367f55251079e86042473ae9966f7c6a58` |

## Criteria

| Criterion | Result | Verdict |
| --- | --- | --- |
| (a1) every terminal step of every closed run has a v5 row | 100% | pass |
| (a2) every eligible step scored by the pair | 100% | pass |
| (a3) live v5 inputs equal the offline recomputation | 100%, 0 mismatching steps | pass |
| (b) clean-run steps predicted `cpu_sandbox` (973 steps, minimum 300) | v5 0.0%, champion 0.0% (limit 2.0% and champion + 1.0 point) | pass |
| (c) w16 model-call and test steps predicted `cpu_sandbox` (659 steps, minimum 150) | v5 86.0% (0.76% abstained), champion 90.1% | **fail** (needs v5 at least the champion's share) |
| w8, descriptive only (658 steps) | v5 16.9%, champion 15.8% | not gated |

"Champion" is the `split-v7` (`step-features-v3`) pair scored offline on the same steps.

## Also recorded (not gated)

- **Timing coverage.** Every executed model-call, test and retrieval step's terminal event
  carried its timing object in every condition (493, 169 and 108 clean; 491, 168 and 108 w16;
  490, 168 and 108 w8), with no null value.
- **Live attribution latency** (`committed_at - step_terminal_received_at`, v5 rows): 3,307 rows,
  median 0.28 s, p90 0.86 s, max 2.24 s (w16 median 0.42 s).
- **Live against offline v5 classes**: 100% agreement on the scored steps.

## Where (c) falls short (descriptive, computed after the result)

Split by step kind with the same populations (`breakdown.json`, read-only, not a criterion):

| w16 | Steps | v5 `cpu_sandbox` | Champion `cpu_sandbox` | Both | v5 only | Champion only |
| --- | --- | --- | --- | --- | --- | --- |
| Model calls | 491 | 86.8% | 92.3% | 402 | 24 | 51 (v5: 48 `none`, 3 abstained) |
| Test steps | 168 | 83.9% | 83.9% | 141 | 0 | 0 |

On w8, v5 marks fewer model calls (13.9% against 14.5%) and more test steps (25.6% against
19.6%). The shortfall on (c) is in model calls under 16 spinning workers, where v5 predicts
`none` for 48 calls the `step-features-v3` pair marks `cpu_sandbox`. Neither pair's labels are
known for these runs (no baseline replay), so this compares predictions, not accuracy.

## Were the missed model calls slowed? (post-hoc, computed after the result)

This analysis was done after the FAIL was known. It does not change the declared verdict, which
stays FAIL, and it sets no threshold. It asks whether the steps behind (c) were actually slowed,
using the `labels-v1.1` rule on the session's own clean runs as each step's baseline.

- **Baseline.** For each task and model-call position (first, second, ... call of the run), the
  12 clean runs of that task give the baseline mean and standard deviation of
  `duration_seconds`. A contended call counts as slowed when its duration exceeds that mean by
  more than max(0.01 s, 3 x sd), the `labels-v1.1` rule. 485 of the 491 w16 calls have the same
  prompt and output token counts as the clean runs at the same position, so the baselines time
  the same calls.
- **Result.** 208 of the 491 w16 model calls were slowed by that rule. Of the 51 calls only the
  champion marked `cpu_sandbox`, **3 were slowed**; of the 24 calls only v5 marked, 14 were slowed.

| Model calls, against the rule | v5 recall | v5 precision | Champion recall | Champion precision |
| --- | --- | --- | --- | --- |
| w16 (208 slowed of 491) | 0.986 | 0.481 | 0.933 | 0.428 |
| w8 (5 slowed of 490) | 0.600 | 0.044 | 0.200 | 0.014 |
| clean (2 slowed of 490) | no call marked | | no call marked | |

- **Why v5 says `none` on those calls.** On the 51 champion-only calls the call itself barely
  slowed: median duration 0.294 s against 0.268 s clean and 0.378 s on the calls both pairs
  marked; output time per token 0.0096 s against 0.0076 s clean and 0.0115 s. Host pressure was as
  high as on the marked calls (host PSI peak 0.51 against 0.52). v5's per-call model-server
  timings show the call was not slowed, so it predicts `none`; the champion, without those
  timings, marks every call made while the host is under pressure.
- **What this means for (c).** Criterion (c) counted predictions under contention and assumed
  every w16 step was slowed; under the label rule 58% of w16 model calls were not. Both pairs
  still mark many unslowed calls under contention (precision under 0.5), so "contention present"
  remains a large source of false `cpu_sandbox` marks. A future real-run check should score
  against the label rule with same-session clean baselines, declared before its runs.

Inputs and scripts: `.data/realrun-v8/check-20261206/posthoc/` (not committed; host paths).

## Files

The session folder (runs, journals, worker log, injection logs, `result.json`, `breakdown.json`)
is kept in the operator's WSL `~/realrun/.data/check-20261206/`, with the declaration, index,
result and breakdown copied to `.data/realrun-v8/check-20261206/`. They hold host paths and are
not committed.
