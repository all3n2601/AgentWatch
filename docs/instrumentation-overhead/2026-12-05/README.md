# Instrumentation overhead under protocol v4, 2026-12-05

Measured under [`instrumentation-overhead-acceptance-v4`](../../instrumentation-overhead-protocol-v4.md)
on the RTX 5070 Laptop (WSL2), host label `rtx5070-laptop-wsl2`. This is the first
instrumentation with the final resource sample at run close (`agent-runner-v5`). The three
verdict files in this folder are the evidence that `overhead-evidence-v7` accepts for
`eval-contract-v6`. Benoy proposed them for acceptance on 2026-12-05; they count only once the repository owner and
the promotion-check owner approve the pull request that adds them.

The protocol document is [`docs/instrumentation-overhead-protocol-v4.md`](../../instrumentation-overhead-protocol-v4.md).

## Why protocol v4

Protocol v3 was measured first, the same day.

| Measurement | v3 verdict |
| --- | --- |
| 1. Per-step | `within_budget` (−0.05% and +0.16%) |
| 2. GPU Ollama | `inconclusive` |
| 3. GPU vLLM | `within_budget` (+1.12% and +1.10%) |

- **Measurement 2's result.** Its second counted attempt measured +1.79%. Its 95% interval
  reached +5.35%, which includes the 5% budget.
- **No v3 attempt was left.** The first two Ollama attempts were infrastructure failures: the
  attempt script had Windows line endings and stopped before measuring. So the two counted
  attempts were v3's last two slots.
- **Why all three were re-measured.** Benoy proposed a new declared measurement, which restarts the attempt count and so needs the
  repository owner's written acceptance. The gate
  accepts verdicts of one acceptance protocol only, so v4 re-measured all three.
- **How v4 differs from v3.** It is v3 word for word, with the attempt count restarted and a line-ending check added.
- **The v3 results.** They are not accepted and not discarded. Redacted copies of the three
  verdicts, every attempt's notes and logs, and every host check are in
  [`protocol-v3/`](protocol-v3/README.md), with the attempt times and each file's SHA-256.

## Settings

- **Code.** A clean clone of `local/record-batch-20261205` at `7b676d2`, on WSL's own disk, with
  Python 3.13. That branch is `origin/main` plus `feature/final-sample-at-run-close` and
  `feature/agent-tasks-second-set`; it is the code that recorded `replay-batch-20261205`.
- **Host.** WSL kernel `6.18.58.1-microsoft-standard-WSL2`, 16 CPUs, NVIDIA GeForce RTX 5070
  Laptop GPU, driver 617.42, on mains power.
- **Per-step.** `python -m agentwatch_agent overhead` against the ingestion API run in WSL
  (`127.0.0.1:8092`) on a dedicated database, `agentwatch_overhead`. Task `fix-mean-empty`. No
  model server was running.
- **GPU Ollama.** `sampling-overhead --model-backend ollama --model qwen3:1.7b`, against the
  Compose Ollama with the GPU override on `127.0.0.1:11435`. No DCGM URL and no GPM file, so the
  run is `resource-sampling-overhead-v1`.
- **GPU vLLM.** `sampling-overhead --model-backend vllm --model Qwen/Qwen3-1.7B@70d244cc86cc`, at
  `cfg-default` (`--gpu-memory-utilization=0.6`, `--max-num-seqs=2`, `--max-model-len=4096`).
  DCGM (`dcgm-exporter` on `127.0.0.1:9400`) and GPM (`agentwatch_worker.gpm_exporter`) probes
  are on, so the run is `resource-sampling-overhead-v2`.
- Default chat options and the 0.25 s sampling interval. No contention injectors.
- Order 1, 2, 3, as declared. Ollama was stopped before vLLM started.

## Host checks

The operator's session ran a host check immediately before every attempt. Each check covered:

- UTC time and power state
- 10 s of CPU use and the busiest processes
- the windows open
- per-process GPU 3D-engine use

An attempt started only after a check passed. Every passing check showed:

- **Power.** On AC.
- **CPU use.** 10.1% to 14.5% of 16 CPUs.
- **Windows open.** VS Code and the Settings app, left idle.
- **Processes.** No browser, game launcher, overlay, file-sync client or native Ollama app.

Three checks failed and were retried a minute later, before any attempt started:

- **Explorer on the GPU.** One check saw 0.11% GPU use by `explorer`.
- **Counter errors.** Two checks could not read the Windows GPU engine counter.

No attempt is deviated.

## Attempts

Every attempt shows the final sample. Measurement 1 names `agent-runner-v5`, and measurements 2
and 3 report `sampling.final_rounds` of 30 and 60.

| Measurement | Attempt | Start (UTC) | Protocol | Relative median change | Attempt file SHA-256 |
| --- | --- | --- | --- | --- | --- |
| 1. Per-step | 1 | 12:09:40 | `agent-overhead-v1` | −0.18% | `3c80cb2b6c84…` |
| | 2 | 12:11:24 | `agent-overhead-v1` | +0.30% | `c25659beeb2b…` |
| 2. GPU Ollama | 1 | 12:13:11 | `resource-sampling-overhead-v1` | −1.13% | `9287f7a6494c…` |
| | 2 | 12:15:13 | `resource-sampling-overhead-v1` | −0.67% | `2ea010233eeb…` |
| 3. GPU vLLM | 1 | 12:17:36 | `resource-sampling-overhead-v2` | +0.66% | `6fcd15b129e5…` |
| | 2 | 12:18:16 | `resource-sampling-overhead-v2` | +1.20% | `ad0ba21c96c3…` |

Each combined verdict is `within_budget`, with every attempt's 95% interval upper bound at most
0.05. The verdicts were judged with `overhead_verdict` from `feature/overhead-protocol-v3` at
`91ce43a`, under `opt-contract-v2` (`0981612d`):

| File | Group | SHA-256 |
| --- | --- | --- |
| `per-step-overhead-verdict.json` | `agent-overhead-v1` | `e4abf6c98581…` |
| `ollama-v1-overhead-verdict.json` | `resource-sampling-overhead-v1` | `8ff3e19b5c6e…` |
| `vllm-overhead-verdict.json` | `resource-sampling-overhead-v2` | `d0d7b84090b1…` |

## Files

The v4 attempt files, attempt notes and host checks are kept in the operator's
`.data/overhead-v4-20261205/` and are not committed. The attempt files were written with an
absolute `--output-dir`, so they hold host paths. Share them only as a copy made with `redact`
that passes `check-redaction`. The three verdict files here contain no host path. The v3 results
are committed as redacted copies in [`protocol-v3/`](protocol-v3/README.md).
