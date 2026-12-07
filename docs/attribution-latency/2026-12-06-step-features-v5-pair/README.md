# Real-pair latency session for the step-features-v5 pair, 2026-12-06

The one session of the [step-features-v5 pair declaration](../step-features-v5-pair-declaration.md),
run after the pair identity commit (`f3f65c8`). Its report is the `LATENCY_REPORT` given to the
pair's final calibration under `eval-contract-v9`.

**Result: within the limit.** Status `completed`; client latency p95 2.69 s over 203 steps against
the 15.0 s limit; no step never visible; one served state, `ready_not_promoted`, throughout, with no
serving-key change; every row `step-features-v5`.

## Session

| | Value |
| --- | --- |
| Code | clean WSL clone at `f3f65c86c010249c7ec4627045d4d91db321c6d5` (`dirty: false`) |
| Started, finished (UTC) | 2026-12-06 14:58:16Z to 15:02:34Z (tool); session folder 14:58:08Z to 15:02:40Z |
| Report | `report.json`, SHA-256 `2b19327c62469c5546e187ecd717c757e991c7a1c3809181e4ea3e973c074bd6` |
| `limit_source` | `pipelines/model/evaluation-contract-v9.toml (eval-contract-v9)` |
| Backend | vLLM `Qwen/Qwen3-1.7B@70d244cc86cc`, no DCGM or GPM sampling; cgroup reader on (`AGENTWATCH_MODEL_SERVER_CGROUP_READER_URL=http://127.0.0.1:18090`) |
| Worker | `127.0.0.1:8091`, `AGENTWATCH_AUTH_MODE=open`, dedicated database `agentwatch_latency_v9` (kept) |
| Served pair | the declared identity, all six values equal (`model_status.identity`) |
| Runs | 18, as declared; exit 0 for `fix-mean-empty`, `fix-median-even`, `fix-fahrenheit-offset` and `fix-slug-case`, exit 1 (task failed, delivery confirmed) for `fix-window-count` and `fix-config-precedence`, in all three rounds |

| Latency | Count | p50 | p95 | Max |
| --- | --- | --- | --- | --- |
| Client (gated) | 203 | 1.99 s | 2.69 s | 2.70 s |
| Server-side (reported) | 203 | 0.63 s | 1.80 s | 1.97 s |

Failed polls: 0. The ADR 0025 concern does not apply to this tool: the runner kept sampling
between steps, so every step became visible while its run was open or at its close, within 2.7 s.

## Preflights and host conditions

- **Preflight 1 (14:51Z)** was refused before any agent ran: the worker started without
  `AGENTWATCH_AUTH_MODE=open` and the model status read returned `401`. Nothing was measured. The
  declaration was amended (`9b3366a`) before preflight 2.
- **Preflight 2 (14:56Z)** served the pair as `ready_not_promoted` and wrote the identity committed
  in `f3f65c8`.
- **Operator host check** before the session (14:57:04Z): PASS (on AC, 4% CPU over 10 s, no
  browser, launcher, overlay or file-sync client, no GPU 3D use above 0.1%). The check before
  preflight 2 first failed to read the GPU engine counter and passed on retry.
- **Observation, reported for review.** The windows open during the session were VS Code, the
  Windows Input Experience and the Windows **Settings** app (`SystemSettings`, with
  `ApplicationFrameHost`), left idle. The script's checks before and after show no CPU or GPU use
  by them (Windows CPU 8.3% and 6.7% over 3 s; no process with GPU engine use). The first
  declaration lists only an editor and a terminal besides the measurement, so this is reported as
  a deviation from its host conditions; under the declaration the session is kept and not rerun.
  The Settings app was closed after the session.

## Files

The session folders (report, session notes, host checks, worker and agent logs) are kept in the
operator's `.data/latency-v9-20261206/`, with the two preflight folders, and are not committed: they
hold host paths. Share them only as a copy made with `redact` that passes `check-redaction`.
