"""The contract's two promotion gates measured outside the dataset: instrumentation overhead and
attribution latency.

Both read evidence files given explicitly and check their identity before judging them against
the evaluation contract's `[overhead]` thresholds. Missing, unreadable, mismatched, failed or
inconclusive evidence keeps the gate short of pass with the reason; nothing here ever turns
absent evidence into a pass.

- `instrumentation_overhead` follows a versioned declaration file (`overhead-evidence.toml`):
  the acceptance protocol verdicts must have been judged under, the measurements the gate
  requires (each a measurement protocol and host label), and the A07 overhead verdicts
  (`overhead-verdict-v1`) accepted for them, each named by file SHA-256, host label,
  measurement protocol and the optimization contract it was judged under. The declaration
  records which verdicts count and why; it is accepted through review of the pull request that
  changes it (docs/evaluation-contract.md). The gate passes only when every required
  measurement has an accepted verdict, given, that is `within_budget` against a budget equal to
  the contract's `max_median_wall_time_increase` and includes no deviated attempt. Any accepted
  verdict that is `over_budget` fails it; a required measurement with no usable verdict keeps it
  `not_evaluated`, and a declaration that requires nothing never passes.
- `attribution_latency` reads one `attribution-latency-v1` report, given with its SHA-256. The
  report must name this contract version and limit, must have measured the model pair being
  evaluated (training and calibration versions and model file hashes, each a nonempty string) in
  one ready state for the whole run, must come from real agent runs (`synthetic_workload` false)
  and must record that its run completed. Its nearest-rank p95 of client latency, recomputed
  from its steps, is compared with `max_attribution_latency_p95_seconds`; fewer than
  MIN_LATENCY_STEPS steps is inconclusive.
"""

import hashlib
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from agentwatch_data.extract import canonical_sha256, parse_json
from agentwatch_data.files import decode_utf8, read_bounded_bytes
from agentwatch_data.overhead_verdict import ADMISSION_PROTOCOLS, CONDITIONS, HOST_LABEL
from agentwatch_data.overhead_verdict import METHOD as VERDICT_METHOD

from agentwatch_model.contract import Contract
from agentwatch_model.metrics import is_number

# pipelines/model/overhead-evidence.toml beside the evaluation contract (workspace install).
DEFAULT_OVERHEAD_EVIDENCE = Path(__file__).resolve().parents[2] / "overhead-evidence.toml"
SELECTION_VERSION = re.compile(r"overhead-evidence-v[1-9][0-9]*")
SELECTION_KEYS = {"version", "evaluation_contract", "acceptance_protocol", "required", "accepted"}
REQUIRED_KEYS = {"protocol", "host_label"}
ENTRY_KEYS = {"sha256", "host_label", "protocol", "contract_version", "contract_sha256", "reason"}
# The acceptance protocol a verdict records (overhead_verdict's `protocol`), named by the
# declaration rather than taken from this module, so a verdict judged under another version of
# the protocol is never counted.
ACCEPTANCE_PROTOCOL = re.compile(r"instrumentation-overhead-acceptance-v[1-9][0-9]*")
SHA256 = re.compile(r"[0-9a-f]{64}")
CONTRACT_ID = re.compile(r"[0-9a-f]{8}")  # a contract's identifier: 8 hex digits of its hash
HASH_DIGITS = 8
MAX_VERDICT_BYTES = 4 * 1024 * 1024
# A 1,000-step report (the live API's per-run bound) is well under 1 MiB.
MAX_LATENCY_REPORT_BYTES = 8 * 1024 * 1024
VERDICT_OUTCOMES = {
    "within_budget": "pass",
    "over_budget": "fail",
    "inconclusive": "inconclusive",
    "not_evaluated": "not_evaluated",
}
# The first outcome present decides a gate made of several verdicts; all must pass to pass.
OUTCOME_PRECEDENCE = ("fail", "not_evaluated", "inconclusive")
# agentwatch_worker.attribution_latency.REPORT_VERSION; a test pins the two equal.
LATENCY_REPORT_VERSION = "attribution-latency-v1"
LATENCY_STATISTIC = "nearest-rank p95 of client_latency_seconds"
LATENCY_PERCENT = 95
READY_STATES = ("ready_promoted", "ready_not_promoted")
# Below this many measured steps the latency gate is inconclusive. Declared 2026-12-04, before any
# report of a real model pair was measured, by reusing bias-v1's minimum slice size
# (min_slice_steps), not from a power calculation. It is a floor, not a confidence bound: from 20
# steps the nearest-rank p95 stops being the maximum, and at 30 it is the 29th value, so one step
# above the limit (3.3% of steps, within the 5% a p95 allows) passes and two (6.7%) fail. The gate
# judges the observed p95 against the contract's limit; a pair whose p95 lies near the limit can
# land on either side, and a margin or interval would need a new contract version.
MIN_LATENCY_STEPS = 30
LIMIT_SOURCE_CONTRACT = re.compile(r"\((eval-contract-v[0-9]+)\)")


class EvidenceError(ValueError):
    """The declaration file cannot be used: a configuration error, not missing evidence."""


class EvidenceUnusable(ValueError):
    """An evidence file that cannot count; the gate stays short of pass with this reason."""


@dataclass(frozen=True)
class OverheadEntry:
    sha256: str
    host_label: str
    protocol: str
    contract_version: str
    contract_sha256: str
    reason: str


@dataclass(frozen=True)
class RequiredMeasurement:
    protocol: str
    host_label: str


@dataclass(frozen=True)
class OverheadSelection:
    version: str
    sha256: str  # 8 hex digits of the canonical hash of the parsed file
    evaluation_contract: str
    acceptance_protocol: str
    required: tuple[RequiredMeasurement, ...]
    accepted: tuple[OverheadEntry, ...]


@dataclass(frozen=True)
class LatencyEvidence:
    """An attribution-latency report and the SHA-256 it was declared with."""

    path: Path
    sha256: str


def text_field(table: dict, key: str, where: str, pattern: re.Pattern | None = None) -> str:
    value = table.get(key)
    if not isinstance(value, str) or not value.strip():
        raise EvidenceError(f"{where} {key} must be a nonempty string")
    if pattern is not None and not pattern.fullmatch(value):
        raise EvidenceError(f"{where} {key} {value!r} must match {pattern.pattern}")
    return value


def instrumentation_protocol(table: dict, where: str) -> str:
    protocol = text_field(table, "protocol", where)
    if protocol not in CONDITIONS or protocol in ADMISSION_PROTOCOLS:
        instrumentation = sorted(set(CONDITIONS) - set(ADMISSION_PROTOCOLS))
        raise EvidenceError(f"{where} protocol must be one of {instrumentation}, not {protocol!r}")
    return protocol


def required_measurement(table: object, index: int) -> RequiredMeasurement:
    where = f"Overhead evidence required[{index}]"
    if not isinstance(table, dict) or set(table) != REQUIRED_KEYS:
        raise EvidenceError(f"{where} keys must be {sorted(REQUIRED_KEYS)}")
    return RequiredMeasurement(
        protocol=instrumentation_protocol(table, where),
        host_label=text_field(table, "host_label", where, HOST_LABEL),
    )


def overhead_entry(table: object, index: int) -> OverheadEntry:
    where = f"Overhead evidence accepted[{index}]"
    if not isinstance(table, dict) or set(table) != ENTRY_KEYS:
        raise EvidenceError(f"{where} keys must be {sorted(ENTRY_KEYS)}")
    return OverheadEntry(
        sha256=text_field(table, "sha256", where, SHA256),
        host_label=text_field(table, "host_label", where, HOST_LABEL),
        protocol=instrumentation_protocol(table, where),
        contract_version=text_field(table, "contract_version", where),
        contract_sha256=text_field(table, "contract_sha256", where, CONTRACT_ID),
        reason=text_field(table, "reason", where),
    )


def load_overhead_selection(path: Path = DEFAULT_OVERHEAD_EVIDENCE) -> OverheadSelection:
    """The declared overhead verdicts; a malformed declaration is a configuration error."""
    try:
        parsed = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as error:
        raise EvidenceError(f"Overhead evidence {path} cannot be read: {error}") from error
    except tomllib.TOMLDecodeError as error:
        raise EvidenceError(f"Overhead evidence {path} is not valid TOML: {error}") from error
    if set(parsed) != SELECTION_KEYS:
        raise EvidenceError(
            f"Overhead evidence keys must be {sorted(SELECTION_KEYS)}, got {sorted(parsed)}"
        )
    for key, what in (("required", "measurements"), ("accepted", "verdict entries")):
        if not isinstance(parsed[key], list):
            raise EvidenceError(f"Overhead evidence {key} must be a list of {what}")
    required = tuple(
        required_measurement(table, index) for index, table in enumerate(parsed["required"])
    )
    if len(set(required)) != len(required):
        raise EvidenceError("Overhead evidence requires the same measurement more than once")
    entries = tuple(overhead_entry(table, index) for index, table in enumerate(parsed["accepted"]))
    # One accepted verdict per required measurement: the gate judges each measurement once.
    accepted_for = [RequiredMeasurement(entry.protocol, entry.host_label) for entry in entries]
    for measurement in accepted_for:
        if measurement not in required:
            raise EvidenceError(
                f"Overhead evidence accepts a verdict for {measurement.protocol} on "
                f"{measurement.host_label}, which it does not require"
            )
        if accepted_for.count(measurement) > 1:
            raise EvidenceError(
                f"Overhead evidence accepts more than one verdict for {measurement.protocol} on "
                f"{measurement.host_label}"
            )
    return OverheadSelection(
        version=text_field(parsed, "version", "Overhead evidence", SELECTION_VERSION),
        sha256=canonical_sha256(parsed)[:HASH_DIGITS],
        evaluation_contract=text_field(parsed, "evaluation_contract", "Overhead evidence"),
        acceptance_protocol=text_field(
            parsed, "acceptance_protocol", "Overhead evidence", ACCEPTANCE_PROTOCOL
        ),
        required=required,
        accepted=entries,
    )


def gate_outcome(gate: dict, outcome: str, reason: str | None = None) -> dict:
    return gate | {"outcome": outcome} | ({"reason": reason} if reason is not None else {})


def read_json_object(raw: bytes, name: str) -> dict:
    try:
        value = parse_json(decode_utf8(raw, name, EvidenceUnusable))
    except ValueError as error:
        raise EvidenceUnusable(f"{name} is not valid JSON: {error}") from error
    if not isinstance(value, dict):
        raise EvidenceUnusable(f"{name} is not a JSON object")
    return value


def verdict_group(
    verdict: dict, entry: OverheadEntry, threshold: float, acceptance_protocol: str
) -> dict:
    """The one group of a verdict the entry accepts, after checking the verdict's identity.

    overhead_verdict writes one combined group per set of matching settings, so a file that
    combined attempts of one protocol and host under differing settings (another task or model)
    has more than one such group and is refused: an accepted verdict file must hold exactly one
    group for its (host_label, protocol).
    """
    if verdict.get("method") != VERDICT_METHOD or verdict.get("protocol") != acceptance_protocol:
        raise EvidenceUnusable(
            f"it is not an {VERDICT_METHOD} verdict under the declared {acceptance_protocol} "
            f"(method {verdict.get('method')!r}, protocol {verdict.get('protocol')!r})"
        )
    judged = verdict.get("contract") if isinstance(verdict.get("contract"), dict) else {}
    declared = (entry.contract_version, entry.contract_sha256)
    if (judged.get("version"), judged.get("sha256")) != declared:
        raise EvidenceUnusable(
            f"it was judged under {judged.get('version')!r} ({judged.get('sha256')!r}), not the "
            f"declared {declared[0]} ({declared[1]})"
        )
    if not isinstance(verdict.get("groups"), list):
        raise EvidenceUnusable("its groups are not a list")
    groups = [
        group
        for group in verdict["groups"]
        if isinstance(group, dict)
        and isinstance(group.get("settings"), dict)
        and group["settings"].get("host_label") == entry.host_label
        and group["settings"].get("protocol") == entry.protocol
    ]
    if len(groups) != 1:
        raise EvidenceUnusable(
            f"it has {len(groups)} groups for {entry.protocol} on {entry.host_label}, not one"
        )
    (group,) = groups
    budgets = verdict.get("budget") if isinstance(verdict.get("budget"), dict) else {}
    budget = group.get("budget", budgets.get("max_median_instrumentation_overhead"))
    if not is_number(budget) or budget != threshold:
        raise EvidenceUnusable(
            f"it was judged against a budget of {budget!r}, not the contract's {threshold}"
        )
    if group.get("verdict") not in VERDICT_OUTCOMES:
        raise EvidenceUnusable(f"its verdict {group.get('verdict')!r} is not a known verdict")
    # A verdict written before deviations were recorded has no flag.
    deviated = group.get("deviated", False)
    if not isinstance(deviated, bool):
        raise EvidenceUnusable(f"its deviated flag {deviated!r} is not true or false")
    if deviated:
        raise EvidenceUnusable("it includes a deviated attempt, which cannot count as evidence")
    return group


def attempt_summary(attempt: object) -> dict | None:
    if not isinstance(attempt, dict):
        return None
    keys = ("attempt", "status", "pairs", "relative_increase", "interval", "verdict")
    return {key: attempt.get(key) for key in keys}


def judge_overhead_entry(
    entry: OverheadEntry,
    given: dict[str, tuple[str, bytes]],
    threshold: float,
    acceptance_protocol: str,
) -> dict:
    """One declared verdict group's outcome, or why it cannot count."""
    record = {
        "sha256": entry.sha256,
        "host_label": entry.host_label,
        "protocol": entry.protocol,
        "contract": {"version": entry.contract_version, "sha256": entry.contract_sha256},
        "accepted_because": entry.reason,
    }
    if entry.sha256 not in given:
        reason = f"declared verdict {entry.sha256[:12]}... was not given"
        return gate_outcome(record, "not_evaluated", reason)
    name, raw = given[entry.sha256]
    record["file"] = name
    try:
        group = verdict_group(read_json_object(raw, name), entry, threshold, acceptance_protocol)
    except EvidenceUnusable as error:
        return gate_outcome(record, "not_evaluated", f"{name}: {error}")
    attempts = group.get("attempts") if isinstance(group.get("attempts"), list) else []
    record |= {
        "verdict": group["verdict"],
        "budget": threshold,
        "attempts": [attempt_summary(attempt) for attempt in attempts],
    }
    reason = f"{entry.protocol} verdict {group['verdict']} on {entry.host_label}"
    return gate_outcome(record, VERDICT_OUTCOMES[group["verdict"]], reason)


def read_given(paths: list[Path]) -> tuple[dict[str, tuple[str, bytes]], list[str]]:
    """The given verdict files by SHA-256, and the reasons any could not be read."""
    given: dict[str, tuple[str, bytes]] = {}
    problems = []
    for path in paths:
        try:
            raw = read_bounded_bytes(path, MAX_VERDICT_BYTES, EvidenceUnusable)
        except EvidenceUnusable as error:
            problems.append(str(error))
            continue
        given[hashlib.sha256(raw).hexdigest()] = (path.name, raw)
    return given, problems


def combined_outcome(outcomes: list[str]) -> str:
    return next((outcome for outcome in OUTCOME_PRECEDENCE if outcome in outcomes), "pass")


def overhead_gate(
    contract: Contract, selection: OverheadSelection, verdict_paths: list[Path]
) -> dict:
    """The instrumentation-overhead gate: every required measurement's accepted verdict."""
    threshold = contract.max_median_wall_time_increase
    gate: dict = {
        "threshold": threshold,
        "declaration": {
            "version": selection.version,
            "sha256": selection.sha256,
            "evaluation_contract": selection.evaluation_contract,
            "acceptance_protocol": selection.acceptance_protocol,
            "required": [
                {"protocol": need.protocol, "host_label": need.host_label}
                for need in selection.required
            ],
        },
    }
    if selection.evaluation_contract != contract.version:
        reason = (
            f"{selection.version} declares overhead evidence for "
            f"{selection.evaluation_contract}, not {contract.version}"
        )
        return gate_outcome(gate, "not_evaluated", reason)
    if not selection.required:
        reason = f"{selection.version} requires no measurement, so the gate cannot pass"
        return gate_outcome(gate, "not_evaluated", reason)
    given, problems = read_given(verdict_paths)
    declared = {entry.sha256 for entry in selection.accepted}
    verdicts = [
        judge_overhead_entry(entry, given, threshold, selection.acceptance_protocol)
        for entry in selection.accepted
    ]
    accepted_for = {(entry.protocol, entry.host_label) for entry in selection.accepted}
    missing = [
        f"{need.protocol} on {need.host_label}"
        for need in selection.required
        if (need.protocol, need.host_label) not in accepted_for
    ]
    gate |= {
        "verdicts": verdicts,
        "missing": missing,
        "unreadable_files": problems,
        # Given but not declared: recorded so a reader sees they were not counted.
        "undeclared_files": sorted(name for sha, (name, _) in given.items() if sha not in declared),
    }
    outcomes = [verdict["outcome"] for verdict in verdicts]
    outcome = combined_outcome(outcomes + ["not_evaluated"] * len(missing))
    if outcome == "pass":
        return gate_outcome(gate, "pass")
    reasons = [verdict["reason"] for verdict in verdicts if verdict["outcome"] != "pass"]
    if missing:
        reasons.append(f"no accepted verdict for {', '.join(missing)}")
    return gate_outcome(gate, outcome, "; ".join(reasons + problems))


def nearest_rank(ordered: list[float], percent: int) -> float:
    """The smallest observed value with at least `percent`% of observations at or below it."""
    rank = -(-percent * len(ordered) // 100)
    return ordered[max(rank, 1) - 1]


def read_latency_report(evidence: LatencyEvidence) -> tuple[dict, str]:
    raw = read_bounded_bytes(evidence.path, MAX_LATENCY_REPORT_BYTES, EvidenceUnusable)
    actual = hashlib.sha256(raw).hexdigest()
    if actual != evidence.sha256:
        raise EvidenceUnusable(
            f"{evidence.path.name} has SHA-256 {actual}, not the declared {evidence.sha256}"
        )
    return read_json_object(raw, evidence.path.name), actual


def check_latency_identity(report: dict, contract: Contract, expected: dict[str, object]) -> None:
    """The report's version, contract and limit, and the model it measured."""
    if report.get("report_version") != LATENCY_REPORT_VERSION:
        raise EvidenceUnusable(
            f"report_version {report.get('report_version')!r} is not {LATENCY_REPORT_VERSION}"
        )
    source = report.get("limit_source")
    named = LIMIT_SOURCE_CONTRACT.search(source) if isinstance(source, str) else None
    if named is None or named.group(1) != contract.version:
        raise EvidenceUnusable(f"its limit_source {source!r} does not name {contract.version}")
    limit = report.get("limit_p95_seconds")
    if not is_number(limit) or limit != contract.max_attribution_latency_p95_seconds:
        raise EvidenceUnusable(
            f"its limit {limit!r} s is not the contract's "
            f"{contract.max_attribution_latency_p95_seconds} s"
        )
    status = report.get("model_status") if isinstance(report.get("model_status"), dict) else {}
    if status.get("state") not in READY_STATES:
        raise EvidenceUnusable(f"no model was serving (model state {status.get('state')!r})")
    identity = status.get("identity") if isinstance(status.get("identity"), dict) else {}
    # A missing value must never match a report that omits the key, so every expected value is
    # a nonempty string, and a report value equal to it is one too.
    unnamed = sorted(
        key for key, value in expected.items() if not isinstance(value, str) or not value.strip()
    )
    if not expected or unnamed:
        raise EvidenceUnusable(
            f"the evaluated pair has no {', '.join(unnamed) or 'identity'} to match the report to"
        )
    differ = sorted(key for key, value in expected.items() if identity.get(key) != value)
    if differ:
        raise EvidenceUnusable(f"it measured another model pair ({', '.join(differ)} differ)")


def client_latencies(report: dict) -> list[float]:
    """Each step's client latency, checked against the report's own step count and p95."""
    steps = report.get("per_step")
    if not isinstance(steps, list) or not steps or len(steps) != report.get("steps"):
        raise EvidenceUnusable("its per_step list does not hold every declared step")
    values = [
        step.get("client_latency_seconds") if isinstance(step, dict) else None for step in steps
    ]
    if not all(is_number(value) and value >= 0 for value in values):
        raise EvidenceUnusable("a step has no finite, non-negative client latency")
    recorded = report.get("client_latency_seconds")
    p95 = recorded.get("p95") if isinstance(recorded, dict) else None
    if p95 != nearest_rank(sorted(values), LATENCY_PERCENT):
        raise EvidenceUnusable("its recorded p95 is not the nearest-rank p95 of its steps")
    return values


def run_consistency(report: dict) -> tuple[list[str], bool, int]:
    """The model states seen, whether the serving key changed, and the never-visible count."""
    states = report.get("model_states_seen")
    if not isinstance(states, list) or not all(isinstance(state, str) for state in states):
        raise EvidenceUnusable("its model_states_seen is not a list of states")
    changed = report.get("serving_key_changed")
    if not isinstance(changed, bool):
        raise EvidenceUnusable(f"its serving_key_changed {changed!r} is not true or false")
    never = report.get("steps_never_visible")
    unseen = never.get("count") if isinstance(never, dict) else None
    # type() rather than isinstance(): a JSON true or false is not a count.
    if type(unseen) is not int or unseen < 0:
        raise EvidenceUnusable(f"its steps_never_visible count {unseen!r} is not a count")
    return states, changed, unseen


def delivery_coverage(report: dict) -> tuple[int, int]:
    """How many attribution rows had no terminal event seen forwarded, and how many bodies the
    real-run tool's proxy could not parse; either can hide a step from the p95."""
    rows = report.get("rows_without_terminal_sent")
    if not isinstance(rows, list) or not all(isinstance(row, str) for row in rows):
        raise EvidenceUnusable("its rows_without_terminal_sent is not a list of steps")
    proxy = report.get("proxy")
    unparsed = proxy.get("unparsed_bodies") if isinstance(proxy, dict) else None
    # type() rather than isinstance(): a JSON true or false is not a count.
    if type(unparsed) is not int or unparsed < 0:
        raise EvidenceUnusable(f"its proxy.unparsed_bodies {unparsed!r} is not a count")
    return len(rows), unparsed


def latency_gate(
    contract: Contract, evidence: LatencyEvidence | None, expected_model: dict[str, object]
) -> dict:
    """The attribution-latency gate from one declared report of the evaluated model pair.

    `expected_model` maps served-identity fields (training_version, calibration_version,
    classifier_sha256, regressor_sha256) to the evaluated pair's values. A value that is not a
    nonempty string never matches, so the gate stays `not_evaluated`; calibrate refuses such a
    pair as a configuration error before it gets here.
    """
    threshold = contract.max_attribution_latency_p95_seconds
    gate: dict = {
        "threshold_seconds": threshold,
        "statistic": LATENCY_STATISTIC,
        "expected_model": expected_model,
    }
    if evidence is None:
        return gate_outcome(gate, "not_evaluated", "No attribution-latency report was given")
    try:
        report, sha256 = read_latency_report(evidence)
    except EvidenceUnusable as error:
        return gate_outcome(gate, "not_evaluated", str(error))
    gate["report"] = {
        "file": evidence.path.name,
        "sha256": sha256,
        "report_version": report.get("report_version"),
        "status": report.get("status"),
        "synthetic_workload": report.get("synthetic_workload"),
        "steps": report.get("steps"),
        "poll_interval_seconds": report.get("poll_interval_seconds"),
        "machine": report.get("machine"),
        "code_revision": report.get("code_revision"),
        "started_at": report.get("started_at"),
        "limit_source": report.get("limit_source"),
    }
    try:
        check_latency_identity(report, contract, expected_model)
    except EvidenceUnusable as error:
        return gate_outcome(gate, "not_evaluated", f"{evidence.path.name}: {error}")
    # Only real agent runs measure the latency a served step sees; a synthetic workload never counts.
    if report.get("synthetic_workload") is not False:
        reason = (
            f"{evidence.path.name}: synthetic_workload is "
            f"{report.get('synthetic_workload')!r}; the gate needs a report of real agent runs"
        )
        return gate_outcome(gate, "not_evaluated", reason)
    # Every attribution-latency-v1 report the worker writes now records `status`. One without it
    # (written before the field existed), or with a blank one, cannot show that its run
    # completed, so it never counts.
    status = gate["report"]["status"]
    if not isinstance(status, str) or not status.strip():
        reason = (
            f"{evidence.path.name}: its status {gate['report']['status']!r} does not record "
            "whether the run completed"
        )
        return gate_outcome(gate, "not_evaluated", reason)
    if gate["report"]["status"] != "completed":
        reason = f"The measurement run is {gate['report']['status']}, not completed"
        return gate_outcome(gate, "inconclusive", reason)
    try:
        states, changed, unseen = run_consistency(report)
    except EvidenceUnusable as error:
        return gate_outcome(gate, "not_evaluated", f"{evidence.path.name}: {error}")
    # check_latency_identity proved the final state is ready; it must be the only state seen.
    if changed or states != [report["model_status"]["state"]]:
        return gate_outcome(gate, "inconclusive", "The served model changed during the run")
    if unseen != 0:
        reason = f"{unseen} step(s) never became visible; a p95 over the rest would flatter it"
        return gate_outcome(gate, "inconclusive", reason)
    try:
        unmatched, unparsed = delivery_coverage(report)
    except EvidenceUnusable as error:
        return gate_outcome(gate, "not_evaluated", f"{evidence.path.name}: {error}")
    if unmatched:
        reason = (
            f"{unmatched} attribution row(s) belong to steps whose terminal event the tool never "
            "saw forwarded, so those steps are missing from the p95"
        )
        return gate_outcome(gate, "inconclusive", reason)
    if unparsed:
        reason = f"the tool's proxy could not parse {unparsed} body(ies), so steps may be missing"
        return gate_outcome(gate, "inconclusive", reason)
    try:
        values = client_latencies(report)
    except EvidenceUnusable as error:
        return gate_outcome(gate, "not_evaluated", f"{evidence.path.name}: {error}")
    p95 = nearest_rank(sorted(values), LATENCY_PERCENT)
    gate |= {"value_seconds": p95, "steps_measured": len(values), "min_steps": MIN_LATENCY_STEPS}
    if len(values) < MIN_LATENCY_STEPS:
        reason = f"{len(values)} steps measured, fewer than the gate's {MIN_LATENCY_STEPS}"
        return gate_outcome(gate, "inconclusive", reason)
    if p95 <= threshold:
        return gate_outcome(gate, "pass")
    return gate_outcome(gate, "fail", f"p95 {p95:.3f} s is above the {threshold} s limit")
