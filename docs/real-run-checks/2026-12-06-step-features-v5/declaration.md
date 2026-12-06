# Real-run check of the step-features-v5 pair: declaration

Proposed by Benoy Joseph (benoyj20) and written on 2026-12-06 (UTC), before any run of this
check; committed before the pair it serves was evaluated on its test split and before any run.
It is an **additional pre-promotion requirement Benoy set** for the first `step-features-v5`
pair ([ADR 0025](../../adr/0025-step-features-v5-live-step-timings.md)): it is not a gate of
`eval-contract-v9`, and no pipeline code reads it. The pair is not registered as champion unless
this check passes, in addition to every contract gate.

It answers what ADR 0025 left open: no `agent-runner-v8` run had been recorded against a live
worker serving a 57-input pair. Fresh agent runs (never replays) are attributed live by the
worker, and the live rows are compared with an offline recomputation and with the current
`step-features-v3` pair on the same steps.

The text below is the declaration exactly as written before any run. Its pass criteria are not
changed after results are seen. The session's scripts are kept with the operator's evidence (they
hold host paths); their SHA-256 at the time of this commit fix them:

| File | SHA-256 |
| --- | --- |
| `declared.txt` | `b856b484f3b6539550dcb0a10d4524c8953afc74b9a28d308491ebbf773e34c6` |
| `setup.sh` | `dc3a8bfc621e8b4200cf6ffb72905e40e316a592ca0e7876de35146ac3676d16` |
| `drive.sh` | `86e05fa50bde73887ae2e1e5e2f40d1df7596f5d6855ec439b231be29e518d26` |
| `session.sh` | `e72fc794dcba4b2655e0d654745685020ac898e5ebdef8309f933afac99a3248` |
| `contended_run.py` | `2b0b5a861d1a4e53eea4d908aeb9434eaf4d1fc134c05d8c0a7995286a08e043` |
| `analyze.py` | `5661fe317853ea87f6aa3a950990cd8c192227b6dde80f5726244a0beeefeb7b` |
| `analyze.sh` | `93d727eed7780f9272cb6040d064dde27e8794140d5173fb770b45e8fa1d9293` |

`declared.txt` is the text below. `setup.sh` makes a clean WSL clone at the commit and checks
that both pairs load as the worker loads them; `drive.sh` runs the host check, creates the
database and starts Ollama and the cgroup reader; `session.sh` runs the declared runs;
`contended_run.py` wraps a run with the bounded CPU spinner; `analyze.py` (run by `analyze.sh`)
computes the criteria from the database and the runs' files.

Notes on terms used below, fixed with the text:

- "The planned final commit" is a commit of `feature/cpu-contention-live-timings`, which merges
  `feature/step-features-live-timings` and `feature/overhead-protocol-runner-v8`.
- "The step-features-v5 pair" is the pair named in
  [the latency declaration](../../attribution-latency/step-features-v5-pair-declaration.md):
  trained by `make train-candidates` on `split-v9`, with its validation-fitted calibration.
- "CHAMPION" is the `split-v7` (`step-features-v3`) pair of 2026-12-05
  (`training-v3+71c4dd58`, classifier `6b91c4b564b6…`, its validation-fitted calibration
  `4e3a81a5…`), the current reference pair; it is scored offline only.

## Declaration

```text
Real-run check of agent-runner-v8 with step-features-v5 served live: declared 2026-12-06,
before any run of this check. Fresh agent runs (`python -m agentwatch_agent run`), never replays.

CODE      The planned final commit: feature/step-features-live-timings with feature/live-step-timings
          and feature/overhead-protocol-runner-v8 merged in, given to every script as an argument
          (recorded in commit.txt), clean WSL clone ~/realrun/code; scripts refuse a dirty tree and
          any runner other than agent-runner-v8.
WORKER    uvicorn from the same clone in WSL on 127.0.0.1:8094, AGENTWATCH_AUTH_MODE=open, dedicated
          database agentwatch_record_v8 (created if missing; nothing else writes to it), serving
          the step-features-v5 pair (57 inputs) given to setup.sh: candidates dir + calibration dir.
          The worker needs an evaluated, calibrated pair; an exploratory candidate cannot be served.
          The pair is not promoted: AGENTWATCH_ALLOW_UNPROMOTED_MODEL=1, and it is reported as such.
CHAMPION  step-features-v3 pair (20 inputs, ~/v7-build/code/.data/candidates with its calibration),
          scored OFFLINE on the same runs' step-features-v3 inputs computed from each run's own
          journal (agentwatch_data.replay_rows.run_feature_rows); never served live here.
MODEL SRV GPU Ollama qwen3:1.7b in agentwatch-ollama-1 (127.0.0.1:11435), cgroup reader on
          (make cgroup-reader-up, 127.0.0.1:18090; every run passes --model-server-cgroup-reader).
TASKS     train/validation task groups only (split-v9): fix-mean-empty fix-slug-case
          fix-fahrenheit-offset fix-price-rounding fix-limit-default fix-password-minimum
          fix-export-separator fix-rank-ties fix-tag-spaces. Never the test groups fix-window-count,
          fix-median-even, fix-config-precedence, fix-duration-hours, fix-page-offset. No test-split
          row is loaded or scored, and nothing under data/held-out is read.
CONDITIONS clean: no injector.
          w16: CpuSpinInjector (cpu-spin-processes-v1, the injector the replay experiments use),
               16 workers, started before the run and stopped after it; bound = run timeout 300 s
               + 60 s; cleanup must be confirmed or the session stops.
          w8:  the same with 8 workers.
          The host needs at least 16 CPUs available to WSL, or the session refuses to start.
COUNTS    12 rounds. One round = for each of the 9 tasks, in a fixed order: one clean run, one w16
          run, one w8 run (27 runs). Planned total 324 runs: 108 per condition, 12 per task and
          condition. A 5 s cool-down follows every contended run.
          Estimated ~4.5-6 min per round (clean ~6 s, w16 ~15 s, w8 ~10 s per run, ~3 s injector
          start/stop), ~60-70 min of runs, ~75-90 min with setup and settling.
          Time cap: the session starts a new round only if 90 minutes minus the elapsed time is at
          least 1.5 x the slowest finished round; it never stops inside a round, so the conditions
          stay balanced. A shortened session is reported with its round count.
          After the last run: 60 s settle for the worker's final attribution passes, then the worker
          is stopped; analysis reads the database and the runs' files only (no API call that could
          trigger attribution).
POPULATIONS
  closed run: `run` exited 0 or 1 (the live run reached a terminal state).
  scored step: an executed step (start tick), not of type `other`, completed, whose live v5 row
               has model outcome `predicted` or `abstained`, and whose offline champion row exists.
  "predicted cpu_sandbox": predicted_class == cpu_sandbox; an abstention counts as not
               cpu_sandbox for both models (abstention is uncertain, never a class).
  model-call steps: model_calls[*].step_id in agent-evidence.json; test steps: run_tests tool
               calls and the runner's verification step (verify-tests); retrieval: search_docs.

PASS CRITERIA (decided now, before any run; not changed after results are seen)
 (a) live serving works:
     a1. every terminal step of every closed run has a step-features-v5 row in
         live_step_attributions (target 100%);
     a2. every completed, executed, non-`other` step's v5 row is scored (outcome predicted or
         abstained) by the configured pair (target 100%);
     a3. for those steps, the live v5 inputs (record.feature_row.features) equal an offline
         recomputation from the same run's journal: each value equal within
         math.isclose(rel_tol=1e-9, abs_tol=1e-12), null only where the other is null
         (target 100% of steps; every mismatching step and input is listed).
 (b) clean-run cpu false alarms: over clean-run scored steps, the share predicted cpu_sandbox by
     v5 (live) <= 2.0%, AND <= the champion's share on the same steps + 1.0 percentage point.
 (c) contended: over w16 scored model-call and test steps, the share predicted cpu_sandbox by v5
     >= the champion's share on the same steps. w8 is reported the same way, descriptively only.
 MINIMUM EVIDENCE: (b) needs >= 300 clean scored steps and (c) >= 150 w16 scored model-call and
     test steps; with fewer, that criterion is INCONCLUSIVE (reported, not passed or failed).
 OVERALL: PASS only if a, b and c all pass. Failed or inconclusive results are kept and
     reported; nothing is re-run or re-tuned to change them.

ALSO RECORDED (not gated)
  - per-step timing coverage per condition: share of executed model-call / test / retrieval steps
    whose terminal live event (journal) carried model_call_timing / test_run_timing /
    retrieval_timing, and how many timing values were null;
  - live attribution latency: committed_at - step_terminal_received_at of v5 rows (median, p90,
    max), overall and per condition, and the share written only at run close;
  - rejected or refused events: delivery.rejected per run (agent-evidence.json), runs exiting 5,
    and 409/422 lines in the worker's access log;
  - v5 offline-scored vs live predicted class agreement (same pair, offline rows);
  - per-condition run outcomes (exit codes, task passed), steps per run, injector logs (workers
    started/reported, cleanup confirmed), backfilled timing events (must be 0 for v8 runs).
```
