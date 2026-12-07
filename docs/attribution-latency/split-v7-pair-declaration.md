# Real-pair attribution latency for the split-v7 pair: declared session

Proposed by Benoy Joseph (benoyj20) on 2026-12-05 (UTC), before any session under it. Like every
declaration, it counts only once the repository owner, Allen (all3n2601), and the
promotion-check owner, Rohit (r7bb), approve the pull request that adds it, and **no session runs
before both approve**. It fixes how the `attribution_latency` gate (`eval-contract-v7`,
`[overhead] max_attribution_latency_p95_seconds = 15.0`) is measured for the `split-v7`
(`step-features-v3`) pair. The [evaluation contract](../evaluation-contract.md) says a later pair
needs its own declaration, with its identity committed before the session and the report's
SHA-256 and UTC times recorded, before its report counts. The
[first declaration](real-pair-declaration.md) covers only the first pair.

## Why a new session

This pair's earlier session (2026-12-05, 20:18:12Z to 20:19:43Z, report `c1f23133e2d1…`) ran
with no declaration of its own and no identity committed before it, so its report is not counted
([session record](2026-12-05-split-v7-pair/README.md), added by #141). The final calibration
that passed the latency gate on that report (`4199519f…`) therefore cannot count as evidence
for the pair ([calibrations](../model-evaluation/2026-12-05-split-v7-calibration/README.md), also
#141). That session stays in the record. It is not a counted session being repeated: none has
been counted for this pair.

## What this session can and cannot achieve

- A counted report from this session settles the `attribution_latency` gate for this pair
  identity only.
- `split-v7` is development evidence ([evaluation contract](../evaluation-contract.md), "Promotion
  budget under `split-v7`"): its test task groups were already scored by earlier evaluations, and
  `make register-model` keeps a model out of `champion` when its report's `evidence` is not
  `held_out`. The recalibration on `split-v7+8f30a508bba3` below therefore stays development
  evidence, whatever its gates show. A counted session does not make this pair eligible for
  `champion`.
- A promotion claim needs a test split of new test tasks that no earlier evaluation scored. This
  session's counted report can be reused for that evaluation as long as the pair identity below
  is unchanged.

## Model pair

These six values are the pair's files on the operator's machine (SHA-256 of each file). The
script's `preflight` mode must report exactly these in `pair-identity.json` before the session,
or the session does not start and nothing is measured. This table changes only by a commit
before any session, reviewed like the rest of this file.

| Field | Value |
| --- | --- |
| `training_version` | `training-v3+71c4dd58` |
| `calibration_version` | `calibration-v1+08119e78` |
| `classifier_sha256` | `6b91c4b564b63451742728095d8df1b3f9c6e110fab269e1a48de45e2c9fe373` |
| `regressor_sha256` | `b7f63006e06b80133954e7c994dc3076f0544073c2653c33256d06e6c9894bd6` |
| `preprocessing_sha256` | `b6973ebd1f6261ac4f11ee5666a1ca62ab44357ab23aef25855d999a4610d081` |
| `calibration_sha256` | `4e3a81a5582447d2022e914bcf87272ede791ef75a201856d29502709295405b` |

The served calibration is the pre-latency one (`blocks_promotion: true`), as in the earlier
session, so the expected served state is `ready_not_promoted` with
`AGENTWATCH_ALLOW_UNPROMOTED_MODEL=1`. The worker checks the pair against the checkout's 20
`step-features-v3` inputs.

## What is the same as the first declaration

The workload, the client and server-side statistics, the acceptance rule, the single session,
the stop rule, the handling of a failed or refused session, the host conditions and the fields
recorded in each report are those of the [first declaration](real-pair-declaration.md), word for
word, with only the differences below. In short:

- 18 agent runs, one at a time: the six tasks `fix-mean-empty`, `fix-window-count`,
  `fix-median-even`, `fix-config-precedence`, `fix-fahrenheit-offset` and `fix-slug-case` in
  that order, for 3 rounds.
- vLLM v0.32.0 serving `Qwen/Qwen3-1.7B@70d244cc86cc` (BF16) on the RTX 5070 Laptop GPU, with
  no DCGM or GPM sampling.
- A 2.0 s poller playing the dashboard.
- Within the limit only if `status` is `completed`, the nearest-rank client p95 over every
  measured step is at most 15.0 s, no step is never visible, at least 30 steps were measured,
  and the served state was one ready state throughout with no serving-key change.
- One session, never stopped early and never repeated to obtain a better number.

## Differences

- **Pair and contract.** The pair above, measured under `eval-contract-v7`, the live contract.
  The report's `limit_source` names `eval-contract-v7`.
- **Code.** A clean clone of `main` at a commit that contains this declaration, after both
  approvals, run from WSL's own disk. The commit is recorded in the report (`code_revision`).
- **Model server CPU reading.** The `model-server-cgroup-reader` Compose service runs
  (`make cgroup-reader-up`) and the agent reads it
  (`AGENTWATCH_MODEL_SERVER_CGROUP_READER_URL=http://127.0.0.1:18090`), as the pair's training
  rows were recorded. The script does not record this variable, so the operator's notes record
  it, and the report's `per_step` feature versions show `step-features-v3`.
- **Operator host check.** Besides the script's `environment-before.txt` and
  `environment-after.txt`, the operator takes a host check immediately before the session that
  lists every running Windows process name, not only the busiest ten, and every window's
  process. The Windows Settings app and every file-sync client (including the OneDrive client)
  must be closed. A check that fails, or does not finish, stops the session before it starts.
  The 2026-12-05 sessions' checks showed Settings open, and the split-v6 one errored.

## After the session

- **Records.** The report's SHA-256 and UTC start and finish times, and redacted copies of the
  session folders and the operator's host check, are committed in a new folder beside this
  file, whatever the result.
- **Calibration.** The pair is calibrated again (`make calibrate`, `split-v7+8f30a508bba3`,
  `overhead-evidence-v10`, the same code commit) with that report as `LATENCY_REPORT` and
  `LATENCY_SHA256`, and the resulting `calibration.json` and report are committed with their
  SHA-256, whatever the gates show. No threshold changes.
- **Test-split ledger.** The recalibration is recorded in `pipelines/model/test-split-uses.toml`
  by the ledger's own rule: if it reproduces the 2026-12-05 `split-v7` predictions byte for byte,
  it is noted on the existing entry; otherwise it is a new entry with a new ledger `version`.
  The pull request that commits the recalibration states which case applied.
- **No promotion.** Registering the pair as champion needs every gate passing on counted
  evidence, `held_out` test evidence (see "What this session can and cannot achieve") and a
  registry comparison on the same split. This declaration promotes nothing.
