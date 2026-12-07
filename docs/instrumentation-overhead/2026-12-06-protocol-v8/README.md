# Instrumentation overhead under protocol v8, 2026-12-06

Measured under [`instrumentation-overhead-acceptance-v8`](../../instrumentation-overhead-protocol-v8.md)
on the RTX 5070 Laptop (WSL2), host label `rtx5070-laptop-wsl2`. This is the first measurement
of `agent-runner-v8`, which sends each model call's, test run's and retrieval call's timings on
its terminal live step event ([ADR 0024](../../adr/0024-live-step-timings.md)), the inputs
`step-features-v5` reads ([ADR 0025](../../adr/0025-step-features-v5-live-step-timings.md)). The
three verdict files in this folder are the evidence that `overhead-evidence-v11`
(`pipelines/model/overhead-evidence-v11.toml`) lists for `eval-contract-v9`. Benoy proposed them
for acceptance on 2026-12-06; they count only once the repository owner and the promotion-check
owner approve the pull request that adds them.

All three combined verdicts are `within_budget`. No attempt is deviated, and no attempt beyond
the two planned per measurement was run.

## Settings

- **Code.** A clean clone of `feature/overhead-protocol-runner-v8` at `ca385d1`, on WSL's own
  disk, with Python 3.13. It holds `agent-runner-v8` (`feature/live-step-timings` at `ccb5593`)
  and the protocol v8 tools (`overhead --step-timings`, `sampling-overhead --step-timings`).
  Every attempt's notes record the commit and a clean tree.
- **Host.** WSL kernel `6.18.58.1-microsoft-standard-WSL2`, 16 CPUs, NVIDIA GeForce RTX 5070
  Laptop GPU, driver 617.42, on mains power.
- **1. Per-step.** `python -m agentwatch_agent overhead --step-timings`, task `fix-mean-empty`,
  against an ingestion API (`uvicorn`) run in WSL from the same clone on `127.0.0.1:8093` with
  `AGENTWATCH_AUTH_MODE=open`, on the dedicated database `agentwatch_overhead_v8`. No model
  server was running.
- **2. GPU Ollama.** `sampling-overhead --step-timings --model-backend ollama --model qwen3:1.7b
  --ollama-url http://127.0.0.1:11435 --model-server-cgroup-reader http://127.0.0.1:18090`,
  against the Compose GPU Ollama in `agentwatch-ollama-1`. No DCGM URL and no GPM file, so the
  run is `resource-sampling-overhead-v7`.
- **3. GPU vLLM.** `sampling-overhead --step-timings --model-backend vllm
  --model-server-cgroup-reader http://127.0.0.1:18090` with the pinned model
  (`Qwen/Qwen3-1.7B@70d244cc86cc`), against `agentwatch-vllm-1` at `cfg-default`. DCGM and GPM
  probes are on, so the run is `resource-sampling-overhead-v8`.
- Default chat options and the 0.25 s sampling interval. No contention injector, agent run or
  other measurement ran during any attempt. Order 1, 2, 3, as declared; Ollama was stopped
  before vLLM started.

## Host checks

A host check ran immediately before every attempt (UTC time and power, 10 s of CPU use and the
busiest processes, the windows open, forbidden processes, per-process GPU 3D-engine use). An
attempt started only after a check passed. Every passing check showed:

- **Power.** On AC.
- **CPU use.** 2.5% to 7.3% of 16 CPUs.
- **Windows open.** VS Code and the Windows Input Experience, left idle.
- **GPU 3D use.** At most VS Code (up to 1.57%); no other process above 0.1%.
- **Processes.** No browser, game launcher, overlay or file-sync client named in the check.

One check failed and was retried before any attempt started: the first check before Ollama
attempt 1 (14:08:36 UTC) showed 0.18% GPU 3D use by `explorer`. The retry at 14:10:54 UTC
passed, and the attempt started at 14:10:55 UTC. Nothing was measured between the two checks.

## Attempts

Every attempt names `agent-runner-v8` and the protocol in the table, and shows the
instrumentation evidence protocol v8 requires:

- **Per-step.** `step_timings` with 30 `steps`, 30 `terminal_events`, `test_run_timing` on all
  30 (`subprocess_wall_seconds` reported 30 times) and no model-call or retrieval timing;
  `delivery.complete` true and `refused` 0.
- **Ollama and vLLM.** 30 `steps` and 30 `terminal_events` with `model_call_timing` on all 30,
  a `resolved` model server identity and 60 reads; `final_rounds` 30 (Ollama) and 60 (vLLM).

| Measurement | Attempt | Start (UTC) | Protocol | Relative median change (95% interval) | Baseline CV | Attempt file SHA-256 |
| --- | --- | --- | --- | --- | --- | --- |
| 1. Per-step | 1 | 14:07:39 | `agent-overhead-v3` | +1.27% (+0.95% to +1.87%) | 0.004 | `da10fc12f46e…` |
| | 2 | 14:08:05 | `agent-overhead-v3` | +1.17% (+0.81% to +1.84%) | 0.006 | `27397a3d8bc3…` |
| 2. GPU Ollama | 1 | 14:10:55 | `resource-sampling-overhead-v7` | −0.75% (−2.37% to +1.18%) | 0.073 | `6fa0f13726ae…` |
| | 2 | 14:11:40 | `resource-sampling-overhead-v7` | +1.71% (+0.99% to +3.06%) | 0.037 | `abb9c6ad76aa…` |
| 3. GPU vLLM | 1 | 14:14:05 | `resource-sampling-overhead-v8` | +0.78% (−1.50% to +3.93%) | 0.029 | `6901fc0bf9f0…` |
| | 2 | 14:14:44 | `resource-sampling-overhead-v8` | +1.65% (+1.24% to +2.10%) | 0.011 | `bffa1eab58d7…` |

Every attempt has 30 pairs, an interval upper bound at most 0.05 and a baseline coefficient of
variation at most 0.15. The verdicts were judged with `overhead_verdict` from the same clone,
with `--acceptance-protocol instrumentation-overhead-acceptance-v8`, under `opt-contract-v2`
(`0981612d`):

| File | Group | Verdict | SHA-256 |
| --- | --- | --- | --- |
| `per-step-overhead-verdict.json` | `agent-overhead-v3` | `within_budget` | `bb4216f904bfceb1fdf7f1f2f8b3d64ffbd02fd57704880be3d1aa413e57692c` |
| `ollama-v7-overhead-verdict.json` | `resource-sampling-overhead-v7` | `within_budget` | `6ab902680d15672dd2421c37c199275bdbbaed0199790738f570766486435dbb` |
| `vllm-v8-overhead-verdict.json` | `resource-sampling-overhead-v8` | `within_budget` | `77743b7cc6774bc6e2810d611c38aa40c5ecd8b84087550ed32d50c71c37bd2b` |

These verdicts measure `agent-runner-v8` only. A runner that also takes `agent-runner-v7`'s
step-task readings (`feature/per-step-cpu-wait`, not merged) needs its own protocol, as
protocol v8 says.

## Files

The attempt files, journals, attempt notes and host checks are kept in the operator's
`.data/overhead-v8/` (attempts and host checks) and session log, and are not committed. The
attempt files were written with an absolute `--output-dir`, so they hold host paths. Share them
only as a copy made with `redact` that passes `check-redaction`. The three verdict files here
contain no host path.
