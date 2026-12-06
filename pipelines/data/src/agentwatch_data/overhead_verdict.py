"""Judge saved overhead measurements against the instrumentation overhead budget (A07).

Applies protocol `instrumentation-overhead-acceptance-v8`
(docs/instrumentation-overhead-protocol-v8.md), `-v6` (docs/instrumentation-overhead-protocol-v6.md), `-v5` (docs/instrumentation-overhead-protocol-v5.md), `-v4` (docs/instrumentation-overhead-protocol-v4.md),
`-v3` (docs/instrumentation-overhead-protocol-v3.md),
`-v2` (docs/instrumentation-overhead-protocol-v2.md) or `-v1`
(docs/instrumentation-overhead-protocol.md), whichever the attempts were measured under:
the command line must name it, so re-judging earlier results never relabels them. All use the
same decision rule, which this module implements, and
the report names the one applied. An attempt the operator marks deviated (`--deviated`, with the
reason) is judged as usual and recorded with its deviation; its group is marked `deviated`, and
protocols v2 to v8 do not accept such a verdict as evidence. It reads the JSON that the agent's
`overhead` (`agent-overhead-v1`, or `-v3` with agent-runner-v8's step timings) and
`sampling-overhead` (`resource-sampling-overhead-v1` to `-v4`, `-v7` and `-v8`; v3 and v4 add the
model server cgroup's edge readings, v7 and v8 add the step timings to them) commands write. It reads their saved output only and never reruns a measurement.

Per attempt, the uninstrumented repetition at index 2k and the instrumented one at 2k + 1 form
a pair. The statistic is `median(instrumented) / median(uninstrumented) - 1` over pairs, with a
paired percentile bootstrap interval using the optimization contract's resamples and level
and a recorded seed. The budget and the baseline stability gate also come from that contract.
Attempts are combined only when their settings match: protocol, task, model and request,
runner version, sampling interval, sampled probe metrics, OS and machine, and the host label
given on the command line (OS and machine alone cannot tell two Linux x86_64 hosts apart).
Fields an attempt does not record are left out rather than compared as null. The same file
given twice is refused. A completed attempt needs the declared 30 pairs. Failed attempts and
attempts saved without per-repetition walls are kept as `not_evaluated`, and a group in which
nothing could be evaluated is `not_evaluated` too.

The agent's `admission-overhead` measurements (`admission-overhead-v1` and `-v2`) are judged
by the same rule against the contract's admission overhead budget
(`max_median_admission_overhead`):
`admission_off` takes the uninstrumented side of each pair and `admission_on` the instrumented
one, so the report's "uninstrumented"/"instrumented" fields mean "without"/"with admission".

Exit codes: 0 when the report was written, whatever the verdict (it is in the report and the
printed summary); 1 when an attempt file, the host label or the contract is invalid, in which
case nothing is written.
"""

import argparse
import hashlib
import json
import math
import re
import statistics
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from agentwatch_data.extract import parse_json
from agentwatch_data.files import json_text, write_atomic
from agentwatch_data.optimization_comparison import bootstrap, coefficient_of_variation
from agentwatch_data.optimization_manifest import (
    ManifestError,
    OptimizationContract,
    load_optimization_contract,
)

PROTOCOL_V1 = "instrumentation-overhead-acceptance-v1"
# v2 (declared 2026-12-04) keeps v1's budget, decision rule and coverage limits; it restarts the
# attempt count and declares the host conditions an attempt must meet.
PROTOCOL_V2 = "instrumentation-overhead-acceptance-v2"
# v3 (declared 2026-12-05) keeps v2's rule and conditions; it measures the instrumentation with the
# final sample at run close and states measurement 2's arguments exactly.
PROTOCOL_V3 = "instrumentation-overhead-acceptance-v3"
# v4 (declared 2026-12-05) keeps v3 word for word and restarts the attempt count: v3's measurement 2
# ended inconclusive with no attempt left, and the gate accepts verdicts of one protocol only.
PROTOCOL_V4 = "instrumentation-overhead-acceptance-v4"
# v5 (declared 2026-12-05) keeps v4's rule and conditions; it measures the instrumentation with the
# model server cgroup's edge readings (agent-runner-v6, ADR 0022) and restarts the attempt count.
PROTOCOL_V5 = "instrumentation-overhead-acceptance-v5"
# v6 (declared 2026-12-05) keeps v5 word for word and restarts the attempt count: v5's measurement 1
# ended inconclusive with no attempt left, and the gate accepts verdicts of one protocol only.
PROTOCOL_V6 = "instrumentation-overhead-acceptance-v6"
# v8 (declared 2026-12-06) keeps v6's rule and conditions; it measures the instrumentation with
# agent-runner-v8's terminal-event step timings (ADR 0024) and restarts the attempt count. v7
# (agent-runner-v7's step-task readings) is declared on another, unmerged branch.
PROTOCOL = "instrumentation-overhead-acceptance-v8"
PROTOCOLS = (PROTOCOL_V1, PROTOCOL_V2, PROTOCOL_V3, PROTOCOL_V4, PROTOCOL_V5, PROTOCOL_V6, PROTOCOL)
METHOD = "overhead-verdict-v1"
REPORT_FILE = "overhead-verdict.json"
DEFAULT_REPORTS = Path(".data/reports/overhead")
DEFAULT_SEED = 0
# Fewer completed attempts cannot show that a difference is stable between attempts.
MIN_COMPLETED_ATTEMPTS = 2
# The repetitions per condition both measurement protocols declare; fewer is not that protocol.
MIN_PAIRS = 30
# A short name for the measured host, never a path or host name, e.g. "benoy-rtx5070-wsl2".
HOST_LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
# (uninstrumented, instrumented) condition names for each measurement protocol.
CONDITIONS = {
    "agent-overhead-v1": ("uninstrumented", "instrumented"),
    # v3: v1 with each instrumented step's terminal event carrying its test-run timing (ADR 0024).
    "agent-overhead-v3": ("uninstrumented", "instrumented"),
    "resource-sampling-overhead-v1": ("unsampled", "sampled"),
    "resource-sampling-overhead-v2": ("unsampled", "sampled"),
    # v3 and v4: v1 and v2 plus the model server cgroup's edge readings around each request.
    "resource-sampling-overhead-v3": ("unsampled", "sampled"),
    "resource-sampling-overhead-v4": ("unsampled", "sampled"),
    # v7 and v8: v3 and v4 with streamed requests and each sampled one run as a model call step
    # whose terminal event carries its timing (ADR 0024).
    "resource-sampling-overhead-v7": ("unsampled", "sampled"),
    "resource-sampling-overhead-v8": ("unsampled", "sampled"),
    "admission-overhead-v1": ("admission_off", "admission_on"),
    "admission-overhead-v2": ("admission_off", "admission_on"),
}
# Every admission measurement protocol: judged against the admission budget, never the
# instrumentation one. v1 paused only before admission_on requests; v2 paces both conditions.
ADMISSION_PROTOCOLS = ("admission-overhead-v1", "admission-overhead-v2")
STATUSES = ("completed", "failed", "cancelled")
WITHIN, OVER, INCONCLUSIVE, NOT_EVALUATED = (
    "within_budget",
    "over_budget",
    "inconclusive",
    "not_evaluated",
)
# Values that must match for attempts to be combined into one verdict.
SETTING_FIELDS = (
    "task_id",
    "model",
    "request_sha256",
    "runner_version",
    "sampling_interval_seconds",
)


class AttemptError(ValueError):
    """An attempt file is unreadable or not a valid overhead measurement."""


@dataclass(frozen=True)
class Attempt:
    number: int  # 1-based position on the command line; tells same-named files apart
    source: str  # parent folder and file name only, never the host path
    source_sha256: str
    status: str
    error: str | None
    settings: dict
    # (uninstrumented, instrumented) wall seconds; None when repetitions were not saved.
    pairs: tuple[tuple[float, float], ...] | None
    unpaired_repetitions: int


def relative_increase(pairs: list[tuple[float, float]]) -> float:
    baseline = statistics.median(base for base, _ in pairs)
    return statistics.median(treated for _, treated in pairs) / baseline - 1


def _wall(measurement, index: int) -> float:
    wall = measurement.get("wall_seconds")
    if isinstance(wall, bool) or not isinstance(wall, int | float):
        raise AttemptError(f"measurement {index} wall_seconds is not a number")
    if not math.isfinite(wall) or wall <= 0:
        raise AttemptError(f"measurement {index} wall_seconds must be finite and positive")
    return float(wall)


def _pairs(measurements, names: tuple[str, str]) -> tuple[tuple[tuple[float, float], ...], int]:
    if not isinstance(measurements, list):
        raise AttemptError("measurements must be a list")
    walls = []
    for position, measurement in enumerate(measurements):
        if not isinstance(measurement, dict):
            raise AttemptError(f"measurement {position} is not an object")
        if measurement.get("index") != position:
            raise AttemptError(f"measurement {position} has index {measurement.get('index')!r}")
        if measurement.get("condition") != names[position % 2]:
            raise AttemptError(
                f"measurement {position} is {measurement.get('condition')!r}; conditions must "
                f"alternate {names[0]}, {names[1]}"
            )
        walls.append(_wall(measurement, position))
    pairs = tuple(zip(walls[0::2], walls[1::2], strict=False))
    return pairs, len(walls) - 2 * len(pairs)


def _setting_value(value, name: str):
    """A comparable setting: a string or a finite number, never an object or NaN."""
    if isinstance(value, str) or (
        isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)
    ):
        return value
    raise AttemptError(f"setting {name} must be a string or a finite number, not {value!r}")


def _probe_metrics(document: dict) -> list[str] | None:
    """The sampled metrics, which identify the probe set (a GPU probe adds gpu.* metrics)."""
    sampling = document.get("sampling")
    counts = sampling.get("availability_counts") if isinstance(sampling, dict) else None
    if counts is None:
        return None
    if not isinstance(counts, dict) or not all(isinstance(key, str) for key in counts):
        raise AttemptError("sampling.availability_counts must map metric names to counts")
    return sorted(counts)


def _settings(document: dict, version: str) -> dict:
    """The attempt's recorded settings; a field it does not record is left out, not null."""
    settings: dict = {"protocol": version}
    host = document.get("host")
    if isinstance(host, dict):
        for field in ("system", "machine"):
            if field in host:
                settings[f"host_{field}"] = _setting_value(host[field], f"host.{field}")
    for field in SETTING_FIELDS:
        if field in document:
            settings[field] = _setting_value(document[field], field)
    metrics = _probe_metrics(document)
    if metrics is not None:
        settings["probe_metrics"] = metrics
    if version in ADMISSION_PROTOCOLS:
        settings |= _admission_settings(document)
    return settings


def _admission_settings(document: dict) -> dict:
    """What an admission measurement ran under: the policy's limits, the service they name,
    whether the inference limit was enforced, and the watcher's poll interval. Attempts that
    differ in any of these measure different admission paths, so they never share a group."""
    settings: dict = {}
    if "policy_poll_seconds" in document:
        settings["policy_poll_seconds"] = _setting_value(
            document["policy_poll_seconds"], "policy_poll_seconds"
        )
    policy = document.get("policy")
    if policy is None:
        return settings  # the measurement failed before reading the policy
    if not isinstance(policy, dict):
        raise AttemptError("policy must be an object")
    limits = policy.get("limits")
    if not isinstance(limits, dict) or not all(
        isinstance(value, int) and not isinstance(value, bool) for value in limits.values()
    ):
        raise AttemptError("policy.limits must map controls to integer limits")
    enforced = policy.get("enforced")
    if not isinstance(enforced, bool):
        raise AttemptError("policy.enforced must be true or false")
    settings["admission_limits"] = json.dumps(limits, sort_keys=True, separators=(",", ":"))
    if policy.get("inference_service") is not None:
        settings["admission_inference_service"] = _setting_value(
            policy["inference_service"], "policy.inference_service"
        )
    settings["admission_inference_enforced"] = "enforced" if enforced else "not_enforced"
    return settings


def _parse_attempt(document) -> tuple[str, str | None, dict, tuple | None, int]:
    if not isinstance(document, dict):
        raise AttemptError("the attempt is not a JSON object")
    protocol = document.get("protocol")
    version = protocol.get("version") if isinstance(protocol, dict) else None
    if version not in CONDITIONS:
        raise AttemptError(f"unknown protocol {version!r}; expected one of {sorted(CONDITIONS)}")
    # `overhead` saves its file only when the measurement completed, without a status.
    status = document.get("status", "completed")
    if status not in STATUSES:
        raise AttemptError(f"status {status!r} is not one of {STATUSES}")
    error = document.get("error")
    if "measurements" not in document:
        return status, error, _settings(document, version), None, 0
    pairs, unpaired = _pairs(document["measurements"], CONDITIONS[version])
    return status, error, _settings(document, version), pairs, unpaired


def read_attempt(path: Path, number: int = 1) -> Attempt:
    source = "/".join(path.parts[-2:])
    try:
        data = path.read_bytes()
    except OSError as error:
        raise AttemptError(f"{source} cannot be read: {error.strerror or error}") from error
    try:
        status, error, settings, pairs, unpaired = _parse_attempt(parse_json(data.decode("utf-8")))
    # AttemptError is a ValueError, so malformed JSON and invalid fields end here alike.
    except (UnicodeDecodeError, ValueError) as error:
        raise AttemptError(f"{source}: {error}") from error
    return Attempt(
        number=number,
        source=source,
        source_sha256=hashlib.sha256(data).hexdigest(),
        status=status,
        error=error if isinstance(error, str) else None,
        settings=settings,
        pairs=pairs,
        unpaired_repetitions=unpaired,
    )


def budget_for(protocol: str, contract: OptimizationContract) -> float:
    """The contract's budget for what a measurement protocol adds to the workload."""
    if protocol in ADMISSION_PROTOCOLS:
        return contract.max_median_admission_overhead
    return contract.max_median_instrumentation_overhead


def _judge(
    attempt: Attempt, contract: OptimizationContract, seed: int
) -> tuple[str, str, float | None, tuple[float, float] | None, float | None]:
    """Verdict, reason, relative increase, interval and baseline CV for one attempt."""
    if attempt.status != "completed":
        return NOT_EVALUATED, f"Attempt {attempt.status}: {attempt.error}", None, None, None
    if attempt.pairs is None:
        reason = "Per-repetition wall times were not saved, so pairs cannot be formed"
        return NOT_EVALUATED, reason, None, None, None
    pairs = list(attempt.pairs)
    increase = relative_increase(pairs) if pairs else None
    cv = coefficient_of_variation([base for base, _ in pairs])
    interval = bootstrap(
        pairs, relative_increase, contract.bootstrap_resamples, contract.interval_level, seed
    )
    budget = budget_for(attempt.settings["protocol"], contract)
    if len(pairs) < MIN_PAIRS:
        reason = f"{len(pairs)} pairs, fewer than the protocol's {MIN_PAIRS}"
        return INCONCLUSIVE, reason, increase, interval, cv
    if cv > contract.max_baseline_cv:
        reason = f"Baseline coefficient of variation {cv:.3f} exceeds {contract.max_baseline_cv}"
        return INCONCLUSIVE, reason, increase, interval, cv
    if interval[1] <= budget:
        return WITHIN, f"Interval upper bound at most {budget}", increase, interval, cv
    if interval[0] > budget:
        return OVER, f"Interval lower bound above {budget}", increase, interval, cv
    return INCONCLUSIVE, f"Interval includes the budget {budget}", increase, interval, cv


def _median(pairs: tuple | None, side: int) -> float | None:
    return statistics.median(pair[side] for pair in pairs) if pairs else None


def attempt_entry(
    attempt: Attempt, contract: OptimizationContract, seed: int, deviation: str | None = None
) -> dict:
    verdict, reason, increase, interval, cv = _judge(attempt, contract, seed)
    return {
        "attempt": attempt.number,
        "source": attempt.source,
        "source_sha256": attempt.source_sha256,
        "status": attempt.status,
        "pairs": len(attempt.pairs) if attempt.pairs is not None else None,
        "unpaired_repetitions": attempt.unpaired_repetitions,
        "median_uninstrumented_seconds": _median(attempt.pairs, 0),
        "median_instrumented_seconds": _median(attempt.pairs, 1),
        "relative_increase": increase,
        "interval": list(interval) if interval is not None else None,
        "baseline_cv": cv,
        "verdict": verdict,
        "reason": reason,
        # What broke the protocol's conditions during the attempt, as the operator recorded it.
        "deviation": deviation,
    }


def combined_verdict(attempts: list[dict]) -> str:
    """A verdict only when enough attempts completed and every completed one agrees.

    `not_evaluated` when no attempt could be evaluated at all, so unavailable evidence is never
    reported as an inconclusive measurement.
    """
    if all(entry["verdict"] == NOT_EVALUATED for entry in attempts):
        return NOT_EVALUATED
    completed = [entry["verdict"] for entry in attempts if entry["status"] == "completed"]
    agreed = len(completed) >= MIN_COMPLETED_ATTEMPTS and len(set(completed)) == 1
    return completed[0] if agreed and completed[0] in (WITHIN, OVER) else INCONCLUSIVE


def _grouped(attempts: list[Attempt], host_label: str) -> list[tuple[dict, list[Attempt]]]:
    groups: dict[str, tuple[dict, list[Attempt]]] = {}
    for attempt in attempts:
        settings = attempt.settings | {"host_label": host_label}
        groups.setdefault(json_text(settings), (settings, []))[1].append(attempt)
    return list(groups.values())


def parse_deviation(text: str) -> tuple[int, str]:
    """`<attempt number>=<reason>` from the command line, the number counting from 1."""
    number, separator, reason = text.partition("=")
    if not separator or not number.strip().isdigit() or not reason.strip():
        raise argparse.ArgumentTypeError(
            f"expected <attempt number>=<reason>, such as 2=browser opened at 14:05 UTC; got {text!r}"
        )
    return int(number), reason.strip()


def check_deviations(deviations: dict[int, str], attempts: int) -> None:
    for number, reason in deviations.items():
        if not 1 <= number <= attempts:
            raise AttemptError(f"deviated attempt {number} is not one of the {attempts} attempts")
        if not reason.strip():
            raise AttemptError(f"deviated attempt {number} needs a reason")


def evaluate(
    paths: list[Path],
    contract: OptimizationContract,
    host_label: str,
    seed: int = DEFAULT_SEED,
    *,
    protocol: str,
    deviations: dict[int, str] | None = None,
) -> dict:
    """Judge attempts all measured on the host named `host_label`, under `protocol`.

    `protocol` has no default, like `--acceptance-protocol`, so no caller can label v1 results
    v2 by leaving it out. `deviations` maps an attempt's 1-based position in `paths` to why it
    deviated from the protocol's conditions.
    """
    if protocol not in PROTOCOLS:
        raise AttemptError(f"acceptance protocol must be one of {PROTOCOLS}, got {protocol!r}")
    deviations = deviations or {}
    check_deviations(deviations, len(paths))
    if not HOST_LABEL.fullmatch(host_label):
        raise AttemptError(
            f"host label {host_label!r} must be 1-64 letters, digits, '.', '_' or '-'"
        )
    attempts = [read_attempt(path, number) for number, path in enumerate(paths, start=1)]
    seen: dict[str, int] = {}
    for attempt in attempts:
        if attempt.source_sha256 in seen:
            raise AttemptError(
                f"attempt {attempt.number} ({attempt.source}) is the same file as attempt "
                f"{seen[attempt.source_sha256]}; one file cannot count as two attempts"
            )
        seen[attempt.source_sha256] = attempt.number
    groups = []
    for settings, members in _grouped(attempts, host_label):
        entries = [
            attempt_entry(attempt, contract, seed, deviations.get(attempt.number))
            for attempt in members
        ]
        groups.append(
            {
                "settings": settings,
                # The budget this group was judged against, chosen by its protocol.
                "budget": budget_for(settings["protocol"], contract),
                "attempts": entries,
                "verdict": combined_verdict(entries),
                # The verdict is reported either way; protocol v2 never accepts a deviated one.
                "deviated": any(entry["deviation"] is not None for entry in entries),
            }
        )
    return {
        "protocol": protocol,
        "method": METHOD,
        "contract": {
            "version": contract.version,
            "status": contract.status,
            "sha256": contract.sha256[:8],
        },
        "budget": {
            "max_median_instrumentation_overhead": contract.max_median_instrumentation_overhead,
            "max_median_admission_overhead": contract.max_median_admission_overhead,
            "max_baseline_cv": contract.max_baseline_cv,
            "min_completed_attempts": MIN_COMPLETED_ATTEMPTS,
            "min_pairs": MIN_PAIRS,
        },
        "bootstrap": {
            "method": "paired_bootstrap_percentile",
            "resamples": contract.bootstrap_resamples,
            "level": contract.interval_level,
            "seed": seed,
        },
        "groups": groups,
        "limitations": [
            "Judges saved measurements only; describes the measured hosts, not other hardware",
            "A failed `overhead` command saves no file, so its failure is not in this report",
            (
                "Runner wall time only; server durations and sampler cost are reported by the "
                "measurement commands without a gate"
            ),
        ],
    }


def _print_summary(report: dict, path: Path, write: Callable[[str], object] = print) -> None:
    write(f"overhead verdict: {path}")
    for group in report["groups"]:
        settings = group["settings"]
        deviated = " (deviated)" if group["deviated"] else ""
        write(f"  {settings['protocol']} on {settings['host_label']}: {group['verdict']}{deviated}")
        for entry in group["attempts"]:
            increase = entry["relative_increase"]
            shown = "n/a" if increase is None else f"{increase:+.2%}"
            write(
                f"    attempt {entry['attempt']} {entry['source']}: {entry['verdict']} "
                f"({shown}); {entry['reason']}"
            )
            if entry["deviation"] is not None:
                write(f"      deviated: {entry['deviation']}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("attempts", type=Path, nargs="+", help="overhead or sampling-overhead JSON")
    parser.add_argument("--contract", type=Path, required=True)
    parser.add_argument(
        "--host-label",
        required=True,
        help="short name of the host every attempt was measured on (not a path or host name)",
    )
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help="bootstrap seed (recorded)")
    parser.add_argument(
        "--acceptance-protocol",
        choices=PROTOCOLS,
        required=True,
        help="acceptance protocol the attempts were measured under; there is no default, so "
        "re-judged v1 results are never labeled v2",
    )
    parser.add_argument(
        "--deviated",
        type=parse_deviation,
        action="append",
        default=[],
        metavar="N=REASON",
        help="attempt N (its position among the attempts, from 1) deviated from the protocol's "
        "conditions, and why; repeat for each deviated attempt",
    )
    parser.add_argument("--output", type=Path, help=f"report directory (default {DEFAULT_REPORTS})")
    args = parser.parse_args(argv)
    try:
        contract = load_optimization_contract(args.contract)
        deviations = dict(args.deviated)
        if len(deviations) != len(args.deviated):
            raise AttemptError("each deviated attempt may be named once")
        report = evaluate(
            args.attempts,
            contract,
            args.host_label,
            args.seed,
            protocol=args.acceptance_protocol,
            deviations=deviations,
        )
    except (ManifestError, AttemptError) as error:
        print(f"Overhead verdict failed: {error}", file=sys.stderr)
        return 1
    path = (args.output or DEFAULT_REPORTS) / REPORT_FILE
    write_atomic(path, json_text(report))
    _print_summary(report, path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
