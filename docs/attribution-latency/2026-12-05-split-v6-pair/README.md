# Real-pair attribution latency: the split-v6 pair, 2026-12-05

Redacted copies of the operator's session folders for the `split-v6` model pair's latency
session. The originals stay with the operator because they hold host paths.

**Status: recorded, not counted.** The [real-pair declaration](real-pair-declaration.md) covers
the first pair only. A later pair needs its own declaration, with its identity committed before
the session and the report's SHA-256 and UTC times recorded, before its report counts
([evaluation contract](../evaluation-contract.md)). This pair had no declaration, and its
identity was not committed before the session. Both are deviations, so this report counts for no
gate. It is kept so the session can be checked, not as promotion evidence.

## Session

| | |
| --- | --- |
| Pre-flight (pair identity written) | 2026-12-05 10:04:17Z |
| Measurement | 2026-12-05 10:04:34Z to 10:06:00Z |
| Operator host check | 2026-12-05 10:02:55Z |
| Code | `ca295d4`, clean |
| Contract named in the report | `eval-contract-v6` |
| Backend | vLLM, `Qwen/Qwen3-1.7B@70d244cc86cc` |
| Workload | the declared 18 runs (six tasks, three rounds) |
| Original `report.json` SHA-256 | `75cd77af5d845a151056a89b3e654577f62c4b77fe4638fda3453cab91bd6a25` |

## Pair served

`ready_not_promoted` throughout, with `step-features-v2` rows.

| Field | Value |
| --- | --- |
| `training_version` | `training-v3+71c4dd58` |
| `calibration_version` | `calibration-v1+08119e78` |
| `classifier_sha256` | `ea7c5bd0bebbdff5ff85200d7c0882fb7ebcd25463778bce59e9498177c6c4ba` |
| `regressor_sha256` | `9984d8d1bc102f3a04261be238205e1cab137b9985f49fed956dc7bb98762557` |
| `preprocessing_sha256` | `bfd4180ddb31ae3057b40fe6f104d60f2a921a6c424725653ddecf45051596b7` |
| `calibration_sha256` | `47214e875601e5201127fa20ec41ee68db811c49083319b760f8080aec34da23` |

The served calibration is the one made before this session. The final calibration made after
it, which records this report, is `3d65064284f86fd7da8db335ae982acb425bab544462c334db4ceb6630b671eb`
(`blocks_promotion: false`); it is not committed.

## Result

- `status: completed`, 203 steps measured, none never visible, no failed poll, serving key
  unchanged.
- Client latency: p50 0.77 s, p95 1.76 s, maximum 2.03 s, against the 15 s limit.
- Server-side latency: p50 0.11 s, p95 0.73 s, maximum 0.96 s.
- 9 steps ended `failed`; their attributions are `not_scored_step_state`.

## Host check

`operator-host-checks/latency-before.txt` was taken two minutes before the session. It did not
finish cleanly: reading the GPU 3D counter failed, so it has no GPU section and no `RESULT`
line. It also lists the Windows Settings app (`ApplicationFrameHost`, `SystemSettings`) among
the open windows. On the 2026-12-04 session, an open Settings window made that session deviated.

## Files

- `preflight/` and `measure/`: the session's `session.txt`, environment listings, worker log,
  model server and status records, `pair-identity.json` (pre-flight) and `report.json`
  (measurement). `measure/agent-logs/` holds each agent run's console log.
- `measure/original-report.json.sha256`: the hash file the session wrote for the original
  report. The committed `report.json` is a redacted copy, so its hash differs.
- `redaction.json` (from `python -m agentwatch_agent redact`, `trace-redaction-v2`) and
  `text-redaction.json` record every file's original and committed SHA-256 and what was
  replaced. The text rules are #132's: window titles replaced, process names kept, host paths
  containing a space replaced whole, byte-order marks removed and line endings LF. The folder
  passes `python -m agentwatch_agent check-redaction`.
- `withheld-files.sha256`: the files kept back. Each agent run's evidence folder
  (`agent-evidence.json`, `live-journal.jsonl`, `vllm-metrics-changes.jsonl`) holds the task's
  prompts and code; the `uv sync` logs hold host paths.
