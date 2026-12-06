# Instrumentation overhead acceptance protocol, version 2

Status: declared 2026-12-04, before any measurement under it. Proposed by Benoy Joseph
(benoyj20). Accepted only through approval of PR #128 by the repository owner and sole
CODEOWNER, Allen (all3n2601), and by the promotion-check owner, Rohit (r7bb). Until both
approve, this is a proposal. A v2 verdict counts as promotion evidence only when the same two
accept it, in writing, on the PR that records the verdict (see
[Clarifications](#clarifications-2026-12-05)). Protocol version
`instrumentation-overhead-acceptance-v2`. Version 1 is
[`instrumentation-overhead-acceptance-v1`](instrumentation-overhead-protocol.md), kept
unchanged with its results in [the A07 report](instrumentation-overhead-report.md).

**Depends on `feature/evaluate-promotion-gates`.** The `instrumentation_overhead` promotion gate
this protocol feeds, its declaration `pipelines/model/overhead-evidence.toml` (the strict
decision, the required measurements below, and the acceptance protocol a verdict must record)
and `agentwatch_model.evidence_gates`, which judges the verdicts, are on that branch. Merge order:
`feature/evaluate-promotion-gates` first, then this branch. That branch does not import this
one; until this one merges, nothing writes a v2 verdict, so the gate stays `not_evaluated`.

## Why a second version

Under v1, the three `within_budget` verdicts each carry a protocol deviation:

- GPU vLLM sampling on 2026-11-20 had browsers open on the measured GPU.
- Its 2026-11-24 rerun used attempts beyond the attempt limit.
- The per-step series 2 on the M2 container started a new series after host conditions changed,
  beyond the attempt limit.

All other v1 verdicts are `inconclusive`. The evaluation contract's
`instrumentation_overhead` gate counts only verdicts measured within their protocol with no
deviation; that is the strict decision recorded in `pipelines/model/overhead-evidence.toml`. So
no v1 verdict can count, and v1's attempt limits are used up. Version 2 restarts the attempt
count, says exactly which host conditions an attempt needs, and names the measurements the gate
requires.

## Unchanged from version 1

These sections of [v1](instrumentation-overhead-protocol.md) apply word for word; their
thresholds must not be tuned after results are seen:

- **Budget:** 5% median wall-time increase, with the 95% interval's upper bound at most 5% for
  `within_budget`, and the 15% baseline coefficient of variation.
- **Decision rule:** paired bootstrap of the relative median increase, 10,000 resamples, recorded
  seed; per-attempt and combined verdicts; grouping by settings and host label.
- **Sampling coverage:** limits, `not_evaluated` below 10 measured gaps. The code still
  identifies these limits as `instrumentation-overhead-acceptance-v1` (`sampling_limits.py`)
  because they are the same.
- **Identical settings** recorded for each GPU attempt, **shared evidence and redaction**, and
  **outputs**.

The verdict is computed by `python -m agentwatch_data.overhead_verdict` (or `make
overhead-verdict`), which records the acceptance protocol it is given:
`--acceptance-protocol` (`ACCEPTANCE_PROTOCOL`) is required and has no default. Pass
`instrumentation-overhead-acceptance-v2` for attempts measured under this protocol, and
`instrumentation-overhead-acceptance-v1` to re-judge v1 results under the same rule, so they are
never labeled v2.

## Measurements the gate requires

All on one host, the RTX 5070 Laptop with WSL2, host label `rtx5070-laptop-wsl2`:

| # | Measurement | Command | Protocol |
| --- | --- | --- | --- |
| 1 | Per-step instrumentation | `python -m agentwatch_agent overhead`, in WSL Ubuntu | `agent-overhead-v1` |
| 2 | Sustained sampling, GPU Ollama | `sampling-overhead` with GPU device arguments, against the pinned GPU Ollama (clarified 2026-12-05: without `--dcgm-url` or `--gpm-file`, and with `AGENTWATCH_DCGM_URL` and `AGENTWATCH_GPM_FILE` unset; otherwise the attempt is `resource-sampling-overhead-v2` and still uses an attempt) | `resource-sampling-overhead-v1` |
| 3 | Sustained sampling, GPU vLLM | `sampling-overhead` with the vLLM model arguments, against vLLM at its `cfg-default` settings (`max-num-seqs` 2, GPU memory 0.6) | `resource-sampling-overhead-v2` |

**Gate rule:** the `instrumentation_overhead` gate passes only when all three combined verdicts
are `within_budget`. It fails if any is `over_budget`. Otherwise it is inconclusive.

Measurement 1 ran in a 1-CPU M2 container under v1. Here it runs in WSL Ubuntu on the laptop
(16 CPUs). The two hosts are not combined.

Measurement 2's required probe set is stated in [Clarifications](#clarifications-2026-12-05).

## Attempts

As in v1:
- two planned attempts per measurement;
- at most four, the extra two only after infrastructure failures;
- every attempt is reported, and none is discarded or replaced because of its result.

The count starts at zero under v2.

The order is measurement 1, then 2, then 3. Ollama and vLLM never run together, because 8 GB of
GPU memory holds one model server. Contention injectors stay off.

## Host conditions for every attempt

Immediately before each attempt, the operator's session records a host check in the attempt
notes. It covers:
- UTC time and power state;
- total CPU use over 10 s and the busiest processes;
- windows open;
- per-process GPU 3D-engine use.

**Allowed while an attempt runs:**
- the Windows display compositor (`dwm`);
- the operator's editor (VS Code) and terminal, left idle;
- the measured stack itself: Docker Desktop with the AgentWatch PostgreSQL container, the model
  server under test, and WSL.

**Required:**
- the laptop on AC power;
- no other application using the GPU above 0.1%;
- no browser, game launcher, game overlay or file-sync client running;
- nothing else running in WSL.

If the check fails, the attempt is not started. Nothing has been measured, so no attempt is
used.

If a condition breaks during an attempt, the attempt finishes and is reported, marked
**deviated**, with what changed and when. Examples: a closed application restarts, or the
laptop leaves AC power. A deviated attempt uses one of the four slots. A combined verdict that
includes a deviated attempt is reported, but it cannot be accepted as overhead evidence for
promotion. The verdict records it: `overhead_verdict --deviated <attempt number>=<reason>`
(repeated for each deviated attempt) stores the reason in that attempt's `deviation` and sets
the group's `deviated` to `true`. The gate refuses a group marked `deviated`. The operator also
keeps the deviation in the attempt notes.

## Limitations

- One laptop GPU in WSL2. The results do not establish cloud, GKE or L4 behaviour.
- `agent-overhead-v1` measures per-step cost around a short fixture, not sustained sampling.
- The display compositor and an idle editor share the GPU in every attempt. That is declared
  here, not a deviation, and it is part of the measured conditions.

## Clarifications (2026-12-05)

Written on 2026-12-05 (12:47 to 12:52 UTC, commits `4c01cd9`, `f6f52f2` and `05575a9`), after
review and after the v2 measurements. v2 was measured on 2026-12-04, 23:14 to 23:25 UTC. Its
results, with the full attempt record, were committed, and proposed for acceptance by Benoy, on PR #132 in
`01d4071` (2026-12-04, 23:32 UTC). So every clarification in this section was written after
those results were seen; the sections below say which ones. They add detail and loosen nothing:
the budget, decision rule, CV limit, coverage limits, 30-pair rule, attempt limits and
measurement order are as declared on 2026-12-04. Whether those results count as promotion
evidence is decided by the acceptors named above, not by this PR.

The text above differs from the declaration (commit `f3d07dc`) only in these later changes,
none of which loosens a rule:

- 2026-12-04 (`f4402c2`): the "Depends on `feature/evaluate-promotion-gates`" block; the
  verdict-command paragraph, where `--acceptance-protocol` changed from defaulting to v2 to
  being required with no default; and the paragraph on recording a deviated attempt with
  `--deviated`.
- 2026-12-05 (after the v2 results were committed): the ownership wording in the status line,
  the pointer to measurement 2's probe set below the measurements table, the note in measurement
  2's table cell, and this section's clarifications on probe sets, attempt counting, failed
  host checks, infrastructure failures, measurement 3's DCGM/GPM choice and v2 versus v1.

**Ownership.** On 2026-12-04 the status line read "Decided by Benoy (repository owner)". That
was wrong: the repository owner and sole CODEOWNER is Allen (all3n2601). The status line now
says who proposed v2 and how it is accepted.

**Who accepts a v2 verdict as promotion evidence.** Only the repository owner, Allen
(all3n2601), and the promotion-check owner, Rohit (r7bb), each in writing on the PR that records
the verdict, that is, the PR that adds it to `accepted` in
`pipelines/model/overhead-evidence.toml`. Until both have accepted it there, a v2 verdict is
reported but is not promotion evidence. A verdict whose group is `deviated`, or that was not
computed with `--acceptance-protocol instrumentation-overhead-acceptance-v2`, cannot be
accepted.

**Measurement 2's probe set.** The table's "with GPU device arguments", inherited from v1, does
not select the protocol. `sampling-overhead` always samples the host CPU probe and the NVML GPU
probe. Its GPU device arguments, `--dcgm-url` and `--gpm-file` (or `AGENTWATCH_DCGM_URL` and
`AGENTWATCH_GPM_FILE`), add service probes, and any service probe, like the vLLM backend, makes
the attempt `resource-sampling-overhead-v2`. So measurement 2 runs the Ollama backend with
neither argument set. Each completed attempt must record protocol `resource-sampling-overhead-v1`
and exactly these ten metrics in `sampling.availability_counts`, which the verdict reports as
`probe_metrics`:

- `cpu.psi.some.avg10.v1`, `cpu.psi.some.total_usec.v1`, `cpu.cgroup.throttled_usec.v1`,
  `cpu.cgroup.usage_usec.v1`, `cpu.cgroup.psi.some.total_usec.v1`;
- `gpu.nvml.utilization.gpu.v1`, `gpu.nvml.utilization.memory.v1`,
  `gpu.nvml.memory.used_bytes.v1`, `gpu.nvml.power.usage_watts.v1`, `gpu.nvml.clock.sm_mhz.v1`.

No `inference.vllm.*`, `gpu.dcgm.*` or `gpu.gpm.*` metric may appear. NVML must have been
opened: none of the five `gpu.nvml.*` metrics may be unavailable or unsupported for the whole
attempt. When NVML cannot be opened, the probe still lists these metrics, as unavailable, so the
names alone do not show that the GPU was sampled. Any round in which a `gpu.nvml.*` reading was
not measured is reported in the attempt notes.

These probe-set conditions apply to a completed attempt, the one that can be judged. They do
not decide what counts as an attempt. Every launched measurement-2 attempt counts toward the
attempt limit, whatever probe set it recorded. That includes one launched with a GPU device
argument set (which records `resource-sampling-overhead-v2`) and one cancelled during warm-up
with no probe metrics. A completed attempt with another probe set cannot support measurement
2's verdict, but it is still reported and still uses an attempt. "Not measurement 2" is never a
reason to leave an attempt out.

This rule was written on 2026-12-05, after the four GPU-argument Ollama attempts of
2026-12-04 (23:16:32, 23:17:23, 23:22:32 and 23:23:24 UTC) had been run and reported. Applied
to them, v2's measurement 2 went beyond the attempt limit: those four, then the two
`resource-sampling-overhead-v1` attempts at 23:24:40 and 23:25:31 UTC, make six launched
attempts against a limit of four, and none of the four was an infrastructure failure. The
2026-12-04 record on PR #132 reports the four as "not counted"; this rule says they count. Whether the two later attempts can still be accepted is for
the acceptors to decide on the PR that records the verdict, with this stated.

**Measurement 3's probe set.** Measurement 3 runs the vLLM backend, so it records the 16
`inference.vllm.*` metrics as well as the CPU and NVML ones. The text declared on 2026-12-04
does not say whether DCGM (`--dcgm-url`) or GPM (`--gpm-file`) is on for measurement 3, and this
clarification does not add a rule for that. As in v1, attempts with different probe sets are not
combined. So the operator records in the attempt notes whether DCGM and GPM were on, and keeps
that the same across all of measurement 3's attempts.

**Failed host checks and stopped attempts.**

- Every host check is kept in the attempt notes, including a failed one, with its time and the
  condition that failed. As declared, a failed check starts nothing and uses no attempt.
- An attempt starts when its measurement command is launched. From then on it counts against
  the attempt limit, whatever happens, and it is reported.
- An attempt is not stopped because a host condition broke. As declared above, it finishes and
  is marked deviated.
- An attempt that stops before finishing (operator interrupt, crash, or infrastructure failure)
  is recorded with its status and reason. `sampling-overhead` saves it as `cancelled` or
  `failed`, and the verdict reports it as `not_evaluated`. `overhead` saves no file when it
  fails, so the attempt notes record it. It uses one of the four attempts. Only an
  infrastructure failure allows the extra two attempts, as in v1.
- An infrastructure failure, following v1's example of the model server not starting, is a
  failure of the host or its tooling before or outside the measured workload. Examples: the
  model server is not reachable when the attempt starts; a script fails because of a CRLF line
  ending or a typo; Docker is not running. A failure inside the measured workload, or in the
  profiler or sampler under test, is a crash. It does not allow an extra attempt.
  The CRLF example was added on 2026-12-05, after protocol v3's first two Ollama attempts
  failed on Windows line endings. v3 carries over these attempt rules, so this example classes
  those two failures as infrastructure failures and gives v3 its extra two attempts.
- Stopping an attempt and starting again until a clean run appears is refused. A stopped attempt
  is never replaced or left out; the next attempt takes the next number, within the limit of
  four.

**v2 and v1 results.** A v2 result neither confirms nor replaces a v1 result. Measurement 1
moves from a 1-CPU M2 container to WSL Ubuntu with 16 CPUs, so the two describe different hosts,
and the v1 verdicts stay as reported in [the A07 report](instrumentation-overhead-report.md),
deviations included.

**Limitation: host conditions are self-reported, and probe conditions are not enforced.** The
host check is the operator's own record. `overhead_verdict` does not read it: an attempt is
marked deviated only through `--deviated`. The verdict records each group's `probe_metrics` and
each attempt file keeps its `sampling.availability_counts`, but `overhead_verdict` does not
check them against the probe sets above. Before accepting a verdict, whoever accepts it reads:

- the attempt notes, including the host checks;
- the probe set, against the one required for that measurement;
- the NVML availability counts.
