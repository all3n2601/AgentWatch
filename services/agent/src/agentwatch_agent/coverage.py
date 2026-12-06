"""Report how one run's resource samples cover its steps, from what the runner journaled.

This is producer-side evidence for checking sampling (method `coverage-v7`), not the
service's window join (B02). It reads `live-journal.jsonl` and `agent-evidence.json` and
applies the live contracts' rules:

- Only the run's own records count: a record for another run makes the journal unusable,
  and records in a clock domain the run never registered are excluded and counted.
- A step's window is `[started_tick_ns, finished_tick_ns)` in its own clock domain; a sample
  exactly at the finish tick is outside it, and samples in another domain never join.
- A step joins only its own registered resource and service (`own`). Other sampled
  resources are reported as `context`: host-wide PSI, the runner's whole cgroup and the whole
  GPU describe what else was happening, never the step's exclusive use.

Statuses use the FeatureRow telemetry vocabulary with the same meanings as the service join
(`step-features-v1`): `missing` (the step never executed, or has no resource or service),
`empty` (no sample stream exists for its resource and service in this run, as for the model
server and the docs index), `unaligned` (streams only in another clock domain), `no_overlap`
(rounds in the domain, none inside the window) and `present`.

A sampling round is one probe reading of one resource (one tick). Expected rounds are the
window's duration over the declared interval, rounded down; a step shorter than one interval
is flagged and has no coverage fraction rather than a misleading 0 or 1. Aggregates use
measured readings only: gauges report min/mean/max, and cumulative counters report their
increase from the first to the last reading inside the window, with the span it covers, or
null when the window holds fewer than two readings or the counter decreased in it (a reset).

From agent-runner-v5, stopping a sampler takes one final round after every step has ended,
off the declared cadence. The evidence lists each final round's ticks, and a `sampling` entry
excludes its final round from the interval statistics (so a short last gap is not counted as
an early round, and does not move the median or the missed-round count) and reports it under
`final_round`. The final round's readings stay in the journal and join step windows like any
other reading. `final_round_evidence` comes from the configuration's runner version, not from
which keys the evidence holds: `expected` from agent-runner-v5 (a run that failed before its
sampler was built still has none), `not_expected` for earlier runners, which took none, and
`unknown` when no runner version is recorded.

From agent-runner-v6 (ADR 0022), a run with a cgroup reader configured also reads the model
server container's cgroup PSI totals just before and just after every model call. Those
readings are not sampling rounds: they are left out of `sampling`, the cadence limits and every
step window, and each model call reports them under `model_server_cpu`, matched by the exact
ticks its evidence records (`model_calls[].model_server_cpu`): each metric's availability at
both edges, its increase when both were measured and the counter did not decrease, and its
stall fraction (increase over the ticks' span, in microseconds), or the reason it is null: an
unmeasured reading or read duration, a reset, reads longer together than 10% of the span, or a
fraction above 1.05 (`model_server_cgroup.stall_fraction`, ADR 0022).

Each executed step also reports its queue (submission to start, runner side), split into the
runner-process admission wait (O03, from the run's admission evidence on the same clock) and
the remaining dispatch, apart from service time where one was measured: Ollama's reported
total for model calls, whose own queue is unavailable, and the search alone for retrieval,
whose index has no queue. The remainder of execution is the runner's own handling, an
estimate. A step that needed a permit but has no usable admission record reports its
admission wait and dispatch as unknown, never as zero.
"""

import json
import re
import statistics
from collections import defaultdict
from itertools import pairwise
from pathlib import Path

from agentwatch_sdk.live import ResourceSample, StepEvent
from pydantic import ValidationError

from agentwatch_agent.admission import ADMITTED_TOOLS
from agentwatch_agent.model_server_cgroup import (
    MODEL_CALL_COUNTER_METRICS,
    MODEL_CALL_METRIC_NAMES,
    READ_SECONDS_METRIC,
    stall_fraction,
)
from agentwatch_agent.resources import COUNTER_METRICS, interval_summary
from agentwatch_agent.sampling_limits import judge_sampling, short_steps
from agentwatch_agent.service_probes import SERVICE_COUNTER_METRICS

# v7 keeps the model-call bracket readings (agent-runner-v6) out of the sampling cadence and
# step windows and reports them per model call; v6 excludes each sampler's final round
# (agent-runner-v5) from the interval statistics and reports it; v5 judges the run's sampling
# against the declared coverage limits (A07) and counts short steps; v4 splits each step's
# queue into admission wait and dispatch (O03); v3 lists `sampling` and `context` as entries
# carrying their full identity, and v2 keyed them by resource ID alone.
# The method names the output shape, so recorded documents stay readable.
COVERAGE_METHOD = "coverage-v7"
SAMPLING_SUMMARIES = ("resource_sampling", "service_sampling")
RUNNER_VERSION_PATTERN = re.compile(r"agent-runner-v(\d+)")
# The first runner whose samplers take a final round when they stop.
FINAL_ROUND_RUNNER_VERSION = 5
RECORD_MODELS = {"resource_sample": ResourceSample, "step_event": StepEvent}
# The live contracts' timing-breakdown tolerance.
TIMING_TOLERANCE_SECONDS = 1e-6
Rounds = dict[tuple[str, int], list[dict]]
Target = tuple[str, str]  # (resource_id, service_id), the contract's join identity


class CoverageError(ValueError):
    """The journal or evidence cannot support a coverage report."""


def read_journal(path: Path) -> tuple[dict | None, list[dict], int]:
    """The run's registration, its valid records deduplicated by identity, and the count of
    unusable lines.

    Raises CoverageError when one identity carries different content: which copy is true
    cannot be decided, so the journal cannot support a report.
    """
    registration = None
    records: dict[str, dict] = {}
    unusable = 0
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                unusable += 1
                continue
            if not isinstance(entry, dict):
                unusable += 1
                continue
            if entry.get("kind") == "registration" and isinstance(entry.get("payload"), dict):
                registration = entry["payload"]
                continue
            if entry.get("kind") != "record":
                continue
            payload = entry.get("payload")
            model = (
                RECORD_MODELS.get(payload.get("record_type")) if isinstance(payload, dict) else None
            )
            try:
                if model is None:
                    raise ValueError("not a step event or resource sample")
                model.model_validate(payload)
            except (ValidationError, ValueError):
                unusable += 1
                continue
            identity = str(payload.get("sample_id") or payload.get("event_id"))
            if records.setdefault(identity, payload) != payload:
                # Exact duplicates are retries; changed content under one identity is not.
                raise CoverageError(f"Journal has conflicting records for identity {identity}")
    return registration, list(records.values()), unusable


def _aggregate(metric: str, readings: list[tuple[int, float]]) -> dict:
    """Measured readings (tick, value) inside one window, in tick order."""
    if not readings:
        return {"measured": 0}
    values = [value for _tick, value in readings]
    if metric in COUNTER_METRICS or metric in SERVICE_COUNTER_METRICS:
        if len(readings) < 2:
            # One reading has nothing to subtract from: an increase of 0 would be invented.
            return {"measured": 1, "increase": None, "increase_span_seconds": None}
        # A counter that went down anywhere in the window was reset: no delta, even if it
        # later climbed back above its first value, and never negative load.
        reset = any(later < earlier for earlier, later in pairwise(values))
        return {
            "measured": len(readings),
            "increase": None if reset else values[-1] - values[0],
            # The increase covers first to last reading, not the whole step window.
            "increase_span_seconds": (readings[-1][0] - readings[0][0]) / 1e9,
        }
    return {
        "measured": len(values),
        "min": min(values),
        "mean": statistics.fmean(values),
        "max": max(values),
    }


FinalTick = tuple[str, str, str, int]  # (resource_id, service_id, clock_id, tick_ns)


def _final_round_ticks(evidence: dict) -> set[FinalTick]:
    """Each sampler's final-round ticks, as its evidence lists them."""
    ticks: set[FinalTick] = set()
    for key in SAMPLING_SUMMARIES:
        summary = evidence.get(key)
        if not isinstance(summary, dict):
            continue
        final = summary.get("final_round")
        entries = final.get("ticks") if isinstance(final, dict) else None
        for entry in entries if isinstance(entries, list) else []:
            if not isinstance(entry, dict):
                continue
            identity = tuple(entry.get(k) for k in ("resource_id", "service_id", "clock_id"))
            tick = entry.get("tick_ns")
            # A malformed entry identifies no reading, so it excludes nothing.
            if all(isinstance(value, str) for value in identity) and type(tick) is int:
                ticks.add((*identity, tick))
    return ticks


BracketKey = tuple[str, str, str, int]  # (resource_id, service_id, clock_id, tick_ns)


def _bracket_ticks(evidence: dict) -> tuple[str, dict[str, tuple[int | None, int | None]]]:
    """Whether model-call readings were configured, and each call's start and end ticks."""
    summary = evidence.get("model_server_cpu")
    if not isinstance(summary, dict):
        return "not_recorded", {}
    if summary.get("status") != "configured":
        return "not_configured", {}
    ticks = {}
    for call in evidence.get("model_calls") or []:
        edges = call.get("model_server_cpu") if isinstance(call, dict) else None
        if not isinstance(edges, dict) or not isinstance(call.get("step_id"), str):
            continue
        ticks[call["step_id"]] = tuple(
            edge.get("tick_ns")
            if isinstance(edge, dict) and type(edge.get("tick_ns")) is int
            else None
            for edge in (edges.get("start"), edges.get("end"))
        )
    return "configured", ticks


def _model_server_cpu(
    event: dict,
    status: str,
    ticks: dict[str, tuple[int | None, int | None]],
    readings: dict[BracketKey, dict[str, dict]],
) -> dict | None:
    """The model server cgroup readings at one model call's edges, as its evidence names them."""
    if event["step_type"] != "model_call":
        return None
    if status != "configured":
        return {"status": status}
    start_tick, end_tick = ticks.get(event["step_id"], (None, None))
    target = (event.get("resource_id"), event.get("service_id"), event["clock_id"])
    start = readings.get((*target, start_tick), {}) if start_tick is not None else {}
    end = readings.get((*target, end_tick), {}) if end_tick is not None else {}
    if not start:
        # The call never started, or its start reading is not in the journal.
        return {"status": "missing", "start_tick_ns": start_tick, "end_tick_ns": end_tick}
    span_ns = end_tick - start_tick if end and end_tick is not None else None
    reads = tuple(_measured(edge.get(READ_SECONDS_METRIC[0])) for edge in (start, end))
    metrics = {}
    for metric, _unit in MODEL_CALL_COUNTER_METRICS:
        first, last = start.get(metric), end.get(metric)
        values = (_measured(first), _measured(last))
        increase = fraction = None
        if not end:
            reason = "no end reading"
        elif None in values:
            reason = "an edge reading was not measured"
        elif None in reads:
            reason = "an edge read's duration was not measured"
        else:
            fraction, increase, reason = stall_fraction(*values, span_ns, reads)
        metrics[metric] = {
            "start_availability": first["availability"] if first else None,
            "end_availability": last["availability"] if last else None,
            "increase_usec": increase,
            "stall_fraction": fraction,
            "stall_fraction_null_reason": reason,
        }
    return {
        # No end reading: a call ended by cancellation is closed after the run stops.
        "status": "present" if end else "incomplete",
        "start_tick_ns": start_tick,
        "end_tick_ns": end_tick if end else None,
        "span_seconds": span_ns / 1e9 if span_ns is not None else None,
        "read_seconds": {"start": reads[0], "end": reads[1]},
        "metrics": metrics,
    }


def _measured(reading: dict | None) -> float | None:
    if reading is None or reading.get("availability") != "measured":
        return None
    return reading["value"]


def _final_round_expectation(evidence: dict) -> str:
    """Whether the run's runner takes a final round when sampling stops (agent-runner-v5)."""
    configuration = evidence.get("configuration")
    version = configuration.get("runner_version") if isinstance(configuration, dict) else None
    match = RUNNER_VERSION_PATTERN.fullmatch(version) if isinstance(version, str) else None
    if match is None:
        return "unknown"
    return "expected" if int(match[1]) >= FINAL_ROUND_RUNNER_VERSION else "not_expected"


def _sampling_entry(
    target: Target, clock_id: str, ticks: list[int], finals: set[FinalTick], declared: float
) -> dict:
    """One target's cadence in one clock domain, its final round apart from the statistics."""
    final = [tick for tick in ticks if (*target, clock_id, tick) in finals]
    scheduled = [tick for tick in ticks if (*target, clock_id, tick) not in finals]
    final_round = None
    if final:
        before = [tick for tick in scheduled if tick < final[-1]]
        final_round = {
            "tick_ns": final[-1],
            "seconds_after_last_scheduled_round": (
                (final[-1] - before[-1]) / 1e9 if before else None
            ),
        }
    return interval_summary(scheduled, declared) | {"final_round": final_round}


def _latest_events(records: list[dict]) -> dict[str, dict]:
    latest: dict[str, dict] = {}
    for record in records:
        if record.get("record_type") != "step_event":
            continue
        current = latest.get(record["step_id"])
        if current is None or record["sequence"] > current["sequence"]:
            latest[record["step_id"]] = record
    return latest


def _resource_window(
    rounds: Rounds | None, clock_id: str, started: int, finished: int, expected: int
) -> dict:
    if not rounds:
        return {"status": "empty"}
    in_domain = {tick: readings for (clock, tick), readings in rounds.items() if clock == clock_id}
    if not in_domain:
        return {"status": "unaligned"}
    inside = sorted(
        (tick, readings) for tick, readings in in_domain.items() if started <= tick < finished
    )
    by_metric: dict[str, list[tuple[int, float]]] = defaultdict(list)
    availability: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for tick, readings in inside:
        for reading in readings:
            availability[reading["metric"]][reading["availability"]] += 1
            if reading["availability"] == "measured":
                by_metric[reading["metric"]].append((tick, reading["value"]))
    return {
        "status": "present" if inside else "no_overlap",
        "rounds_in_window": len(inside),
        "coverage": min(len(inside) / expected, 1.0) if expected else None,
        "availability": {metric: dict(counts) for metric, counts in availability.items()},
        "measured": {metric: _aggregate(metric, by_metric[metric]) for metric in availability},
    }


def _difference(total: float | None, part: float | None) -> float | None:
    if total is None or part is None:
        return None
    difference = total - part
    return difference if difference >= -TIMING_TOLERANCE_SECONDS else None


class Admissions:
    """A run's admission evidence: whether admission was configured, and its records by step.

    A record joins a step only when both its step and span IDs match. A step with more than one
    record has conflicting evidence and is reported as inconsistent, never last-write-wins.
    """

    def __init__(self, evidence: dict):
        configured = evidence.get("admission")
        self.records: dict[str, dict] = {}
        self.conflicting: set[str] = set()
        self.required: set[str] = set()
        if not isinstance(configured, dict):
            # Runners before agent-runner-v4 had no admission: nothing waited for a permit.
            self.status = "not_recorded"
            return
        if configured.get("status") != "configured":
            self.status = "not_configured"
            return
        self.status = "configured"
        for record in evidence.get("admissions") or []:
            if isinstance(record, dict) and isinstance(record.get("step_id"), str):
                step_id = record["step_id"]
                if step_id in self.records:
                    self.conflicting.add(step_id)
                self.records[step_id] = record
        # The steps the runner admits: every model call, the tools it admits, verification.
        for call in evidence.get("model_calls") or []:
            if isinstance(call, dict) and isinstance(call.get("step_id"), str):
                self.required.add(call["step_id"])
        for call in evidence.get("tool_calls") or []:
            if (
                isinstance(call, dict)
                and call.get("name") in ADMITTED_TOOLS
                and isinstance(call.get("step_id"), str)
            ):
                self.required.add(call["step_id"])
        verification = evidence.get("verification")
        if isinstance(verification, dict) and isinstance(verification.get("step_id"), str):
            self.required.add(verification["step_id"])

    def queue(self, event: dict) -> dict:
        """The step's queue split into admission wait and the remaining runner dispatch."""
        submitted, started = event["submitted_tick_ns"], event["started_tick_ns"]
        queue = (started - submitted) / 1e9
        if self.status != "configured":
            # No admission happened, so the whole queue is runner dispatch.
            return {
                "queue_seconds": queue,
                "admission": self.status,
                "admission_wait_seconds": None,
                "dispatch_queue_seconds": queue,
            }
        unknown = {
            "queue_seconds": queue,
            "admission": "inconsistent",
            "admission_wait_seconds": None,
            "dispatch_queue_seconds": None,
        }
        if event["step_id"] in self.conflicting:
            return unknown
        record = self.records.get(event["step_id"])
        if record is None:
            required = event["step_id"] in self.required
            return {
                "queue_seconds": queue,
                "admission": "missing" if required else "not_required",
                "admission_wait_seconds": None,
                "dispatch_queue_seconds": None if required else queue,
            }
        arrived, admitted = record.get("arrived_tick_ns"), record.get("admitted_tick_ns")
        consistent = (
            record.get("outcome") == "admitted"
            and record.get("span_id") == event["span_id"]
            and record.get("clock_id") == event["clock_id"]
            and all(type(tick) is int for tick in (arrived, admitted))
            and submitted <= arrived <= admitted <= started
        )
        if not consistent:
            # Another span's record, another clock's ticks or an impossible order: unknown.
            return unknown
        wait = (admitted - arrived) / 1e9
        return {
            "queue_seconds": queue,
            "admission": "admitted",
            "admission_wait_seconds": wait,
            "dispatch_queue_seconds": queue - wait,
            "admission_policy_version": record.get("policy_version"),
            "admission_limit": record.get("limit"),
            "admission_enforced": record.get("enforced"),
        }


def _timing(event: dict, call_timing: dict | None, admissions: Admissions) -> dict:
    """Admission wait and runner dispatch apart from the service time measured for the call."""
    started = event["started_tick_ns"]
    execution = (event["finished_tick_ns"] - started) / 1e9
    timing = admissions.queue(event) | {"execution_seconds": execution}
    if call_timing is None:
        return timing
    if event["step_type"] == "retrieval":
        service = call_timing.get("service_wall_seconds")
        queue = {
            "service_queue_seconds": None,
            "service_queue_availability": call_timing.get("index_queue_availability"),
            "service_queue_reason": call_timing.get("index_queue_reason"),
        }
    else:
        service = call_timing.get("server_total_seconds")
        queue = {
            "service_queue_seconds": call_timing.get("observed_queue_seconds"),
            "service_queue_availability": call_timing.get("observed_queue_availability"),
            "service_queue_reason": call_timing.get("observed_queue_reason"),
        }
    return timing | {
        "service_method": call_timing.get("method"),
        "service_seconds": service,
        **queue,
        # Execution outside the service: runner handling, an estimate across two timers.
        "outside_service_seconds": _difference(execution, service),
    }


def _call_timings(evidence: dict) -> dict[str, dict]:
    timings = {}
    for call in evidence.get("model_calls", []):
        if isinstance(call, dict) and isinstance(call.get("timing"), dict):
            timings[call.get("step_id")] = call["timing"]
    for call in evidence.get("tool_calls", []):
        details = call.get("evidence") if isinstance(call, dict) else None
        if isinstance(details, dict) and isinstance(details.get("timing"), dict):
            timings[call.get("step_id")] = details["timing"]
    return timings


def _step_coverage(
    event: dict,
    rounds: dict[Target, Rounds],
    scopes: dict[str, str | None],
    declared: float,
    call_timing: dict | None,
    admissions: Admissions,
    model_server_cpu: dict | None,
) -> dict:
    started, finished = event.get("started_tick_ns"), event.get("finished_tick_ns")
    base = {
        "step_id": event["step_id"],
        "step_type": event["step_type"],
        "state": event["state"],
        "resource_id": event.get("resource_id"),
    }
    if model_server_cpu is not None:
        base["model_server_cpu"] = model_server_cpu
    if started is None or finished is None:
        return base | {"window": None, "status": "missing", "own": {"status": "missing"}}
    # Integer nanoseconds: float floor division would expect 2 rounds in 0.3 s at 0.1 s.
    expected = (finished - started) // round(declared * 1e9)
    window = {
        "clock_id": event["clock_id"],
        "started_tick_ns": started,
        "finished_tick_ns": finished,
    }

    def resource(target: Target) -> dict:
        return _resource_window(rounds.get(target), event["clock_id"], started, finished, expected)

    own_target = (event.get("resource_id"), event.get("service_id"))
    if None in own_target:
        own = {"status": "missing"}
    else:
        own = {"resource_id": own_target[0], "service_id": own_target[1]} | resource(own_target)
    # Entries carry their full identity: a resource sampled under two services stays two.
    context = [
        {"resource_id": resource_id, "service_id": service_id, "scope": scopes.get(resource_id)}
        | resource((resource_id, service_id))
        for resource_id, service_id in sorted(rounds)
        if (resource_id, service_id) != own_target
    ]
    return base | {
        "window": window,
        "duration_seconds": (finished - started) / 1e9,
        "expected_rounds": expected,
        "shorter_than_interval": expected == 0,
        "status": own["status"],
        "own": own,
        "context": context,
        "timing": _timing(event, call_timing, admissions),
    }


def coverage_report(run_dir: Path) -> dict:
    evidence_path = run_dir / "agent-evidence.json"
    journal_path = run_dir / "live-journal.jsonl"
    for path in (evidence_path, journal_path):
        if not path.is_file():
            raise CoverageError(f"{path.name} is missing from {run_dir.name}")
    try:
        evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
        declared = evidence["configuration"]["sampling_interval_seconds"]
    except (json.JSONDecodeError, KeyError, TypeError) as error:
        raise CoverageError(
            f"agent-evidence.json has no declared sampling interval: {error}"
        ) from error
    if isinstance(declared, bool) or not isinstance(declared, (int, float)) or declared <= 0:
        raise CoverageError("The declared sampling interval is not a positive number")
    run_id = evidence.get("run_id")
    if not isinstance(run_id, str):
        raise CoverageError("agent-evidence.json has no run ID (the run was never registered)")
    registration, records, unusable = read_journal(journal_path)
    if registration is None or not isinstance(registration.get("clock_ids"), list):
        raise CoverageError("live-journal.jsonl has no run registration with clock IDs")
    foreign = {record["run_id"] for record in records} - {run_id}
    if foreign:
        raise CoverageError(f"Journal has records for {len(foreign)} other run(s)")
    clocks = set(registration["clock_ids"])
    unregistered = [record for record in records if record["clock_id"] not in clocks]
    records = [record for record in records if record["clock_id"] in clocks]

    rounds: dict[Target, Rounds] = defaultdict(lambda: defaultdict(list))
    # Model-call bracket readings (agent-runner-v6) are not rounds of any sampler.
    brackets: dict[BracketKey, dict[str, dict]] = defaultdict(dict)
    for record in records:
        if record.get("record_type") != "resource_sample":
            continue
        if record["metric"] in MODEL_CALL_METRIC_NAMES:
            key = (
                record["resource_id"],
                record["service_id"],
                record["clock_id"],
                record["tick_ns"],
            )
            brackets[key][record["metric"]] = record
            continue
        target = (record["resource_id"], record["service_id"])
        rounds[target][(record["clock_id"], record["tick_ns"])].append(record)
    # Scope describes what the resource measures, so every service of a resource shares it.
    # These are also the resources the run configured for sampling: one without any sample
    # makes the coverage verdict `not_met`.
    # Host probes and HTTP service probes (agent-runner-v3) each have their own summary.
    scopes = {
        entry["resource_id"]: entry.get("scope")
        for key in SAMPLING_SUMMARIES
        for entry in (evidence.get(key) or {}).get("resources", [])
        if isinstance(entry, dict) and isinstance(entry.get("resource_id"), str)
    }
    finals = _final_round_ticks(evidence)
    # One entry per target and clock domain: ticks of different clocks are never compared.
    sampling = []
    for (resource_id, service_id), by_tick in sorted(rounds.items()):
        ticks: dict[str, list[int]] = defaultdict(list)
        metrics: dict[str, set[str]] = defaultdict(set)
        for (clock_id, tick), readings in by_tick.items():
            ticks[clock_id].append(tick)
            metrics[clock_id].update(reading["metric"] for reading in readings)
        for clock_id in sorted(ticks):
            sampling.append(
                {"resource_id": resource_id, "service_id": service_id, "clock_id": clock_id}
                | _sampling_entry(
                    (resource_id, service_id), clock_id, sorted(ticks[clock_id]), finals, declared
                )
                | {"metrics": sorted(metrics[clock_id])}
            )
    timings = _call_timings(evidence)
    admissions = Admissions(evidence)
    bracket_status, bracket_ticks = _bracket_ticks(evidence)
    steps = [
        _step_coverage(
            event,
            rounds,
            scopes,
            declared,
            timings.get(event["step_id"]),
            admissions,
            _model_server_cpu(event, bracket_status, bracket_ticks, brackets),
        )
        for event in sorted(_latest_events(records).values(), key=lambda e: e["submitted_tick_ns"])
    ]
    return {
        "method": COVERAGE_METHOD,
        "run_id": run_id,
        "task_id": evidence.get("task", {}).get("task_id"),
        "run_status": evidence.get("status"),
        "declared_interval_seconds": declared,
        "unusable_journal_lines": unusable,
        "unregistered_clock_records": len(unregistered),
        "registered_resources": [
            {"resource_id": r.get("resource_id"), "resource_class": r.get("resource_class")}
            for r in registration.get("resources", [])
            if isinstance(r, dict)
        ],
        "sampling": sampling,
        "final_round_evidence": _final_round_expectation(evidence),
        "model_call_readings": bracket_status,
        "sampling_limits": judge_sampling(
            sampling, declared, set(scopes) - {entry["resource_id"] for entry in sampling}
        ),
        "short_steps": short_steps(steps),
        "steps": steps,
    }
