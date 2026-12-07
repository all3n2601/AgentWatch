# Real-run check 2 of the step-features-v5 pair: result, 2026-12-06

The one session of the [declaration](declaration.md) (commit `a9a25ef`), which scores criterion
(c) against the `labels-v2` noise rule with same-session clean baselines. It follows
[check 1](../2026-12-06-step-features-v5/README.md), which FAILED its criterion (c) and stays
failed. The check-2 criterion was chosen after check 1's result and its post-hoc analysis were
known; the session's runs are new and the thresholds were declared before them.

**Result: PASS.** (a), (b) and (c1-c3) all pass. Nothing was rerun or re-tuned.

## Session

| | Value |
| --- | --- |
| Code | clean WSL clone at `a9a25efa6bef965cd92c10afde2ae432787c1b70`, `agent-runner-v8` |
| Runs | ended 18:42:28Z, 12 rounds, 324 runs: 108 per condition; 96 exit 0 and 12 exit 1 (`fix-slug-case`) per condition; no exit 5, no injector failure |
| Worker | `127.0.0.1:8094`, open auth, database `agentwatch_record_v8`, the same pair as check 1 (`ready_not_promoted`) |
| Model server | GPU Ollama `qwen3:1.7b`, cgroup reader on; host check PASS before the session (the Settings app was closed first) |
| Delivery | 0 rejected records, 0 worker `409`/`422` responses |
| `result.json` | SHA-256 `5aa708e43c6592d229b810f6337f31240cf64254481060416d02b6380fa2b58b` |
| `index.csv` | SHA-256 `d717e286f03809202ff8153a852a66a6d60e095c4354914ba7fb436c01c2b19d` |

## Criteria

| Criterion | Result | Verdict |
| --- | --- | --- |
| (a1, a2, a3) live v5 rows, scored, inputs equal offline | 100%, 100%, 100% (0 mismatching steps) | pass |
| (b) clean steps predicted `cpu_sandbox` (973 steps) | v5 0.0%, champion 0.0% | pass |
| (c) population | 1,313 w16 and w8 model-call and test steps with a baseline (4 without), 507 slowed | |
| (c1) recall | v5 0.880, champion 0.852 (needs v5 >= champion - 0.02) | pass |
| (c2) precision | v5 0.603, champion 0.595 (needs v5 >= champion - 0.02) | pass |
| (c3) F1 | v5 0.715, champion 0.701 (needs v5 >= champion) | pass |

## Also recorded (not gated)

| Against the rule | Steps | Slowed | v5 recall / precision | Champion recall / precision |
| --- | --- | --- | --- | --- |
| w16 model calls | 489 | 266 | 0.996 / 0.598 | 0.944 / 0.555 |
| w16 test steps | 168 | 150 | 0.907 / 0.944 | 0.920 / 0.945 |
| w8 model calls | 488 | 6 | 1.000 / 0.060 | 0.667 / 0.050 |
| w8 test steps | 168 | 85 | 0.459 / 0.736 | 0.459 / 0.812 |

- Check 1's criterion (c) on this session's w16 steps: v5 89.4%, champion 90.9%. By that
  criterion v5 would fail again; it counts marks on unslowed steps as hits.
- Both pairs still mark many unslowed steps under contention (precision about 0.6), and v5 is less
  precise than the champion on w8 test steps.
- Live attribution latency: 3,307 rows, median 0.31 s, p90 0.89 s, max 3.46 s. Live and offline v5
  classes agree on 100% of scored steps.

## Files

Session folder in the operator's WSL `~/realrun/.data/check2-20261206/`; declaration, index,
result and analysis output copied to `.data/realrun-v8/check2-20261206/`. They hold host paths and
are not committed.
