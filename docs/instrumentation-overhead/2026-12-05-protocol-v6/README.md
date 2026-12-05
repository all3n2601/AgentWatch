# Instrumentation overhead under protocol v6, 2026-12-05

Measured under [`instrumentation-overhead-acceptance-v6`](../../instrumentation-overhead-protocol-v6.md)
on the RTX 5070 Laptop (WSL2), host label `rtx5070-laptop-wsl2`. This is the first
instrumentation with the model server cgroup's edge readings around every model call
(`agent-runner-v6`, [ADR 0022](../../adr/0022-step-features-v3-model-server-cpu-stall.md)). The
three verdict files in this folder are the evidence that `overhead-evidence-v10` accepts for
`eval-contract-v7`. Benoy proposed them for acceptance on 2026-12-05; they count only once the repository owner and
the promotion-check owner approve the pull request that adds them.

## Why protocol v6

Protocol v5 was measured first, the same day, from 19:35 to 19:46 UTC, from a clean clone at
`a3b554d` (`agent-runner-v6`).

| Measurement | v5 verdict |
| --- | --- |
| 1. Per-step | `inconclusive` |
| 2. GPU Ollama | `within_budget` (+0.21% and −0.87%) |
| 3. GPU vLLM | `within_budget` (+1.62% and +1.42%) |

- **Measurement 1's result.** Its first attempt measured +0.27%, but its uninstrumented
  baseline's coefficient of variation was 0.168, above the 0.15 limit, so that attempt was
  inconclusive. Its second attempt was `within_budget` (+0.31%).
- **No v5 attempt was left.** Both planned attempts ran. The extra two are allowed only after
  infrastructure failures, and a noisy baseline is not one.
- **An infrastructure stop.** Before measurement 2's first attempt, the reader probe ran 3 s
  after the reader started, before the reader answered. Nothing was measured and no attempt was
  used. The run resumed at measurement 2.
- **Why all three were re-measured.** Benoy proposed a new declared measurement, which restarts the attempt count and so needs the
  repository owner's written acceptance. The gate
  accepts verdicts of one acceptance protocol only, so v6 re-measured all three.
- **How v6 differs from v5.** It is v5 word for word, with the attempt count restarted. Its
  verdicts are put forward for acceptance whatever they are.
- **The v5 results.** They are kept in the operator's `.data/overhead-v5-20261205/`, are not
  accepted, and are not discarded. A within-budget v6 per-step verdict does not erase v5's
  inconclusive one: the per-step baseline's variability on this host is part of the evidence.

## Settings

- **Code.** A clean clone of `feature/model-server-cpu-stall` at `a734b39`, on WSL's own disk,
  with Python 3.13. It is the commit that declared protocol v6, with `agent-runner-v6`.
- **Host.** WSL kernel `6.18.58.1-microsoft-standard-WSL2`, 16 CPUs, NVIDIA GeForce RTX 5070
  Laptop GPU, driver 617.42, on mains power.
- **Per-step.** `python -m agentwatch_agent overhead` against the ingestion API run in WSL
  (`127.0.0.1:8092`) on a dedicated database, `agentwatch_overhead`. Task `fix-mean-empty`. No
  model server was running.
- **GPU Ollama.** `sampling-overhead --model-backend ollama --model qwen3:1.7b
  --model-server-cgroup-reader http://127.0.0.1:18090`, against the Compose GPU Ollama in
  `agentwatch-ollama-1` on `127.0.0.1:11435`. No DCGM URL and no GPM file, so the run is
  `resource-sampling-overhead-v3`.
- **GPU vLLM.** `sampling-overhead --model-backend vllm --model Qwen/Qwen3-1.7B@70d244cc86cc
  --model-server-cgroup-reader http://127.0.0.1:18090`, against `agentwatch-vllm-1` at
  `cfg-default` (`--gpu-memory-utilization=0.6`, `--max-num-seqs=2`, `--max-model-len=4096`).
  DCGM (`dcgm-exporter` on `127.0.0.1:9400`) and GPM (`agentwatch_worker.gpm_exporter`) probes
  are on, so the run is `resource-sampling-overhead-v4`.
- Default chat options and the 0.25 s sampling interval. No contention injectors.
- Order 1, 2, 3, as declared. Ollama was stopped before vLLM started.

## Host checks

The operator's session ran a host check immediately before every attempt. Each check covered:

- UTC time and power state
- 10 s of CPU use and the busiest processes
- the windows open
- running browsers, game launchers, overlays and file-sync clients
- per-process GPU 3D-engine use

An attempt started only after a check passed. Every passing check showed:

- **Power.** On AC.
- **CPU use.** 5.1% to 9.4% of 16 CPUs.
- **Windows open.** VS Code and the Settings app, left idle.
- **GPU 3D use.** Only `dwm` and VS Code.
- **Processes.** No browser, game launcher, overlay or file-sync client process named in the
  check. The check before vLLM attempt 2 listed the background service `OneDrive.Sync.Service`
  at 0.07% CPU among the busiest processes; the check names the OneDrive client (`OneDrive`),
  not this service. Checked afterwards: the service process had run since 2026-11-21, so it was
  also present, idle, during every protocol v4 and v5 attempt, and the OneDrive client
  (`OneDrive.exe`) was not running. The operator does not treat the idle helper service as a
  running file-sync client, so no attempt is marked deviated; this is reported for review.

One check failed and was retried before any attempt started. The first check before per-step
attempt 1 (19:50 UTC) could not read the Windows GPU engine counter, so it gave no result; it
also listed Chrome among the busiest processes. The retry at 19:52 UTC passed with no browser
running.

No attempt is deviated.

## Attempts

Every attempt names `agent-runner-v6` and shows the final sample (`final_rounds` 30, 30 and 60
for measurements 1, 2 and 3). Every attempt of measurements 2 and 3 shows a `resolved` model
server identity and 60 reads.

| Measurement | Attempt | Start (UTC) | Protocol | Relative median change | Attempt file SHA-256 |
| --- | --- | --- | --- | --- | --- |
| 1. Per-step | 1 | 19:52:43 | `agent-overhead-v1` | −0.26% | `e2556266b07e…` |
| | 2 | 19:53:09 | `agent-overhead-v1` | −0.10% | `e0b99c0f3db8…` |
| 2. GPU Ollama | 1 | 19:53:40 | `resource-sampling-overhead-v3` | −0.67% | `837ff1435947…` |
| | 2 | 19:54:25 | `resource-sampling-overhead-v3` | −1.17% | `51de90809f7c…` |
| 3. GPU vLLM | 1 | 19:56:56 | `resource-sampling-overhead-v4` | +1.35% | `630e35b8766b…` |
| | 2 | 19:57:40 | `resource-sampling-overhead-v4` | +1.28% | `19fa1f9fa03a…` |

Each combined verdict is `within_budget`, with every attempt's 95% interval upper bound at most
0.05 and every baseline's coefficient of variation at most 0.15 (the largest, 0.122, is Ollama
attempt 2). The verdicts were judged with `overhead_verdict` from the same clone, under
`opt-contract-v2` (`0981612d`):

| File | Group | SHA-256 |
| --- | --- | --- |
| `per-step-overhead-verdict.json` | `agent-overhead-v1` | `4e45dae2e744…` |
| `ollama-v3-overhead-verdict.json` | `resource-sampling-overhead-v3` | `e9e383952154…` |
| `vllm-overhead-verdict.json` | `resource-sampling-overhead-v4` | `5cb294f24399…` |

## Files

The attempt files, attempt notes, host checks and the v5 results are kept in the operator's
`.data/overhead-v6-20261205/` and `.data/overhead-v5-20261205/`, and are not committed. The
attempt files were written with an absolute `--output-dir`, so they hold host paths. Share them
only as a copy made with `redact` that passes `check-redaction`. The three verdict files here
contain no host path.
