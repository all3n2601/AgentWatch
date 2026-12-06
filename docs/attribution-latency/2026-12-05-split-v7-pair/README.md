# Real-pair attribution latency: the split-v7 pair, 2026-12-05

Redacted copies of the operator's session folders for the `split-v7` (`step-features-v3`)
model pair's latency session. The originals stay with the operator because they hold host
paths.

**Status: recorded, not counted.** The [real-pair declaration](real-pair-declaration.md) covers
the first pair only. A later pair needs its own declaration, with its identity committed before
the session and the report's SHA-256 and UTC times recorded, before its report counts
([evaluation contract](../evaluation-contract.md)). This pair had no declaration, and its
identity was not committed before the session. Both are deviations, so this report counts for no
gate. It is kept so the session can be checked, not as promotion evidence.

## Session

| | |
| --- | --- |
| Pre-flight (pair identity written) | 2026-12-05 20:17:54Z |
| Measurement | 2026-12-05 20:18:12Z to 20:19:43Z |
| Operator host check | none found with the session's files |
| Code | `9b3a1d0`, clean |
| Contract named in the report | `eval-contract-v7` |
| Backend | vLLM, `Qwen/Qwen3-1.7B@70d244cc86cc`, with the model server cgroup reader |
| Workload | the declared 18 runs (six tasks, three rounds) |
| Original `report.json` SHA-256 | `c1f23133e2d1f74308ed816ee9834dd5b26ed8c70caa7adfce92c456d86c67f3` |

## Pair served

`ready_not_promoted` throughout, with `step-features-v3` rows (20 model inputs).

| Field | Value |
| --- | --- |
| `training_version` | `training-v3+71c4dd58` |
| `calibration_version` | `calibration-v1+08119e78` |
| `classifier_sha256` | `6b91c4b564b63451742728095d8df1b3f9c6e110fab269e1a48de45e2c9fe373` |
| `regressor_sha256` | `b7f63006e06b80133954e7c994dc3076f0544073c2653c33256d06e6c9894bd6` |
| `preprocessing_sha256` | `b6973ebd1f6261ac4f11ee5666a1ca62ab44357ab23aef25855d999a4610d081` |
| `calibration_sha256` | `4e3a81a5582447d2022e914bcf87272ede791ef75a201856d29502709295405b` |

The served calibration is the one made before this session, with `blocks_promotion: true`. The
record says a final calibration made after the session passed all 11 gates; that file has not
been found on the operator's machine, so the claim has no file behind it.

## Result

- `status: completed`, 203 steps measured, none never visible, no failed poll, serving key
  unchanged, no unmatched row.
- Client latency: p50 1.15 s, p95 2.51 s, maximum 2.58 s, against the 15 s limit.
- Server-side latency: p50 0.14 s, p95 0.80 s, maximum 2.36 s.
- 194 steps ended `completed` and 9 `failed`.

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
