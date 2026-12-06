# Real-run check 2 of the step-features-v5 pair: declaration, 2026-12-06

Declared before any run of this check. The text below is the declaration as given to the
session scripts (copied into the session folder as `declared.txt`).

The analysis code was tried on check 1's existing runs before this commit, to confirm it runs.
That dry run is not evidence for this check, and check 1's FAIL is unchanged.

```text
Real-run check 2 of agent-runner-v8 with step-features-v5 served live, scored against the label
rule: declared 2026-12-06, before any run of this check. Fresh agent runs, never replays.

WHY A SECOND CHECK  Check 1 (docs/real-run-checks/2026-12-06-step-features-v5) FAILED its
          criterion (c), which counted cpu_sandbox predictions on every w16 step as if every
          such step were slowed. A post-hoc analysis of check 1 (same README) found 58% of w16
          model calls were not slowed under the labels-v1.1 / labels-v2 noise rule. Check 1's
          FAIL stands and is kept. Check 2 is a new session with new runs and the criterion
          below, declared before any of its runs; nothing from check 1's runs is reused.

UNCHANGED FROM CHECK 1  CODE (a clean WSL clone ~/realrun/code at the commit that adds this
          declaration, agent-runner-v8), WORKER (127.0.0.1:8094, open auth, database
          agentwatch_record_v8, serving the same step-features-v5 pair pair-v9 candidates +
          calibration, not promoted), CHAMPION (split-v7 step-features-v3 pair scored offline on
          the same runs), MODEL SRV (GPU Ollama qwen3:1.7b, cgroup reader on), TASKS (the 9
          train/validation task groups; never a test group, nothing under data/held-out),
          CONDITIONS (clean, w16, w8 with cpu-spin-processes-v1), COUNTS (12 rounds x 9 tasks x
          clean/w16/w8 = 324 runs, 90-minute cap, balanced rounds), the population definitions,
          and criteria (a) and (b) with their thresholds and minimums.

LABEL RULE FOR THIS CHECK (the labels-v2 noise rule, applied to live runs)
  step duration: duration_seconds of the step's offline step-features-v5 row (equal to the live
          row by criterion a3).
  position: a model-call step's position is its 1-based order among the run's model-call steps;
          a test step's position is its order among the run's test steps (run_tests and
          verify-tests), both in terminal-event order of the run's journal.
  baseline of a contended (w16 or w8) step: the durations of the scored steps of this session's
          clean runs of the same task, same kind and same position; for a model call only
          those whose model_prompt_tokens AND model_output_tokens equal the contended call's
          (so the baseline times the same call). A step with fewer than 5 baseline durations
          has no baseline: it is counted and reported, and left out of (c).
  slowed: duration - mean(baseline) > max(0.01 s, 3.0 x sample stdev(baseline)).

PASS CRITERIA (decided now, before any run; not changed after results are seen)
 (a), (b): exactly as check 1.
 (c) against the label rule: population = w16 and w8 scored model-call and test steps with a
     baseline. Positive = slowed; predicted positive = predicted_class cpu_sandbox (an
     abstention counts as not cpu_sandbox). With recall R, precision P and F1 for v5 (live)
     and for the champion (offline) on the same steps:
       c1. R_v5 >= R_champion - 0.02
       c2. P_v5 >= P_champion - 0.02
       c3. F1_v5 >= F1_champion
 MINIMUM EVIDENCE: (b) >= 300 clean scored steps; (c) >= 150 slowed steps in its population.
     With fewer, that criterion is INCONCLUSIVE.
 OVERALL: PASS only if a, b and c (c1, c2, c3) all pass. Failed or inconclusive results are
     kept and reported; nothing is re-run or re-tuned to change them.

ALSO RECORDED (not gated)  check 1's criterion (c) share on this session's w16 steps; R, P, F1
  per condition and per kind; steps without a baseline; timing coverage; live attribution
  latency; rejected/refused events; v5 offline vs live class agreement; exit codes.
```
