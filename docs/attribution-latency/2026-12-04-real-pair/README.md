# Real-pair attribution latency session, 2026-12-04

One session under [the real-pair declaration](../real-pair-declaration.md), measured with
`deploy/diagnostics/real-pair-attribution-latency.sh` on the RTX 5070 Laptop (WSL2), for the
first `step-features-v2` pair (`training-v3+71c4dd58`, `calibration-v1+08119e78`). The files
here are redacted copies of the operator's session folders; the originals stay with the
operator because they hold host paths.

**Status: deviated, not promotion evidence.** The Windows Settings app was opened during the
session (below). Under the strict rule only evidence measured within its declared protocol with
no deviation counts, so this session does not stand as promotion evidence, even though the
`attribution_latency` gate computes `pass` from the report.

## Timeline (UTC, 2026-12-04)

Each time comes from the files themselves, or from git for commits.

| Time | Event | Source |
| --- | --- | --- |
| 23:27:06.10 | Pre-flight started (code `88faaa5`) | `preflight/session.txt` |
| 23:27:23.50 | Pre-flight finished, exit 0 | `preflight/session.txt` |
| 23:27:35 | Pair identity committed to the declaration (`2b7879d`) | git committer date |
| 23:27:40 | Operator's host check before the session | `operator-host-checks/latency-before.txt` |
| 23:28:04.10 | Session started (code `2b7879d`, tracked files clean) | `measure/session.txt` |
| 23:28:05.26 | Script's host check before the first agent run | `measure/environment-before.txt` |
| 23:28:10.98 | Measurement tool started | `measure/report.json` `started_at` |
| 23:29:29.15 | Measurement tool finished | `measure/report.json` `finished_at` |
| 23:29:29.22 | Script's host check after the last agent run | `measure/environment-after.txt` |
| 23:29:34.81 | Session finished, exit 0 | `measure/session.txt` |
| 23:29:45 | Operator's host check after the session | `operator-host-checks/latency-after.txt` |

The 18 agent runs took 78.0 s of wall time in all, 6.0 s at most (`agent_runs` in the report).
What happened to the report afterwards (`make calibrate`, `register-model`) is in
[the model evaluation record](../../model-evaluation/2026-12-04/README.md).

## Result

From `measure/report.json`:

- `status` `completed`, `synthetic_workload` `false`, 18 agent runs (12 exited 0, 6 exited 1;
  none timed out), 203 steps (194 `completed`, 9 `failed`), every terminal event acknowledged
  `applied`.
- Client latency: p50 0.761 s, nearest-rank p95 **1.768 s** against the 15.0 s limit, maximum
  1.987 s. No step was never visible.
- Server-side latency (database clock, decides nothing): p50 0.117 s, p95 0.720 s, maximum
  1.013 s.
- 38 polls, spaced 2.000 s at p50 and 2.0002 s at most; no failed poll.
- `rows_without_terminal_sent` empty, `proxy.unparsed_bodies` 0, `proxy.upstream_errors` 0.
- One model state seen (`ready_not_promoted`), serving key unchanged, feature version
  `step-features-v2`; model outcomes: 193 predicted, 1 abstained, 9 not scored (failed steps).

The `attribution_latency` gate computes `pass` on the original report for this pair. The report
has no deviation field, so that `pass` does not reflect the deviation below.

## Host conditions

- The before checks (script and operator) show only VS Code, Explorer and the Windows input
  host with a window, on AC power.
- **Both after checks list the Windows Settings app open** (`SystemSettings` and
  `ApplicationFrameHost` windows), which neither before check shows. The declaration allows
  only `dwm`, one idle editor and one idle terminal besides the measurement, and says "a
  session whose recorded checks show other activity is kept and reported as a protocol
  deviation, not rerun". The session is recorded as deviated, kept and not rerun, and it does
  not stand as promotion evidence.

## Files

| File | Original SHA-256 | Committed copy |
| --- | --- | --- |
| `measure/report.json` | `43b32e1a4b63ae7cbfdd3f02a7964eda652568b9ba2d04eac78bfc3de15b8e8d` | 4 host paths replaced; `ed37238c756a…` |
| `preflight/pair-identity.json` | `5e786c9ef1708b4588d4fcfb6099ae596cb519267acaf408f6ae1c022dd946ab` | 2 host paths replaced; `b464614ca4d0…` |
| `measure/session.txt` | `0a8ac7b4cba1fb8a3fd577dc1a143044b20b01bb854cbbcd9dbe3f0325e8bbd0` | 3 host paths replaced; `5e28ed32780c…` |
| `preflight/session.txt` | `3ddc1130e689d630592951bf1944c5e83c05217510ee0e7ba24dbe4fa6859aba` | 3 host paths replaced; `8c7873e8f342…` |

- `measure/original-report.json.sha256` is the session's own `report.json.sha256`, unchanged:
  the hash `make calibrate` was given. The committed `report.json` differs from it only in the
  four replaced path strings (the agent's Python and output folder, the pair's two folders) and
  in being re-serialized as indented JSON.
- `preflight/` and `measure/` also hold the model server's and worker's status, both host
  checks and the worker log; `measure/agent-logs/` holds each agent run's two-line log.
  `operator-host-checks/` holds the operator's own checks, with window titles removed.
- `redaction.json` (from `python -m agentwatch_agent redact`, `trace-redaction-v2`) and
  `text-redaction.json` record every file's original and committed SHA-256 and what was
  replaced. The folder passes `python -m agentwatch_agent check-redaction`.
- `withheld-files.sha256` lists the files kept back: each agent run's evidence folder
  (`agent-evidence.json`, `live-journal.jsonl`, `vllm-metrics-changes.jsonl`), which hold the
  task's prompts and code, and the `uv sync` logs.
