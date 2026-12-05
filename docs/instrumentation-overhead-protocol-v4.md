# Instrumentation overhead acceptance protocol, version 4

Status: declared 2026-12-05, before any measurement under it. Proposed by Benoy Joseph
(benoyj20) on 2026-12-05, after protocol v3's measurement 2 ended inconclusive with no attempt
left. It restarts the attempt count after that result, so it is a new declared measurement that
the repository owner and sole CODEOWNER, Allen (all3n2601), and by the promotion-check owner, Rohit (r7bb), must accept in writing on the pull request that adds it;
until both do, it is a proposal. Protocol version `instrumentation-overhead-acceptance-v4`. Version 3 is
[`instrumentation-overhead-acceptance-v3`](instrumentation-overhead-protocol-v3.md). It is kept
unchanged, and so are its results.

## Why a fourth version

Protocol v3 was measured on 2026-12-05:

| # | Measurement | v3 verdict |
| --- | --- | --- |
| 1 | `agent-overhead-v1` | `within_budget` (-0.05% and +0.16%) |
| 2 | `resource-sampling-overhead-v1` | `inconclusive` |
| 3 | `resource-sampling-overhead-v2` | `within_budget` (+1.12% and +1.10%) |

- **Measurement 2 was inconclusive.** Its second counted attempt measured +1.79%, but the 95%
  interval reached +5.35%, which includes the 5% budget. Its baseline varied more (CV 9.6%)
  than the first attempt's (6.9%).
- **v3 has no attempt left.** Its first two Ollama attempts were infrastructure failures: the
  attempt script had Windows line endings and stopped before measuring. So the two counted
  attempts used v3's last two slots.
- **The gate needs one acceptance protocol.** The promotion gate's overhead declaration names a
  single acceptance protocol for every accepted verdict. A v4 verdict for measurement 2 cannot be
  combined with v3 verdicts for measurements 1 and 3. So v4 re-measures all three.

v4's three combined verdicts are the ones put forward for acceptance, whatever they are. A v4
verdict that is `inconclusive` or `over_budget` is reported as it is. No further protocol version
may be declared to re-measure a v4 result without the owner's decision. The v3 verdicts are kept
and reported; they are not discarded because v4 exists.

## Unchanged from version 3

Everything in v3 applies word for word, including the measurements, commands, protocols and
order, except the line-ending check at the end of this section, which v4 adds. That covers:

- v3's "show the final sample" rule;
- its host conditions;
- the rules v3 carries from v2: budget and decision rule, sampling coverage, identical settings,
  the gate rule, attempts and their limits, and deviations.

Thresholds must not be tuned after results are seen. The attempt count starts at zero under v4.
Attempts measured under v3 are never counted for v4.

The attempt script must have Unix line endings before the first attempt. A script that fails to
parse is an infrastructure failure, as before. It still uses an attempt slot, so it is checked
before measuring.

## Limitations

These are v3's limitations. In addition, v4 exists because a v3 verdict was inconclusive. Its
measurements repeat v3's, so a reader should consider both versions' results together, not v4's
alone.
