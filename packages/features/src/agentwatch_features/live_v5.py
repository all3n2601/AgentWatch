"""`step-features-v5`: step-features-v3 plus each step's own timings and its run's context.

ADR 0025 (docs/adr/0025-step-features-v5-live-step-timings.md). Every step-features-v3 feature is
computed by `agentwatch_features.live_v3`, unchanged; this module appends 37 features, all
computable from one live run's own records once its terminal step events carry the optional
timings of ADR 0024 (`model_call_timing`, `test_run_timing`, `retrieval_timing`). They are the
`ALL_noC` family of the 2026-12-06 study of readings step-features-v3 left unused, in its order:

- Model server (11), from a model call's own `model_call_timing`: seconds per output and per
  prompt token, server load, unattributed and client-outside-server seconds, time to first
  output, first output to last chunk (may be negative; kept), the request tick's offset from the
  step's start, the two token counts, and the runner's overhead (execution minus the client's
  wall time around the request).
- GPU (5), whole-device gauges on the step's clock over `[start - 0.25 s, finish + 0.25 s]`:
  the mean and maximum utilization, the mean SM clock, power and memory utilization. With no
  reading inside the window, the latest reading at or before its start stands in.
- Previous-step gap (1): this step's submission tick minus the finish tick of the step before
  it in the run's history (below); it may be negative (the steps overlapped).
- Test and retrieval sub-timings (8): a test run's subprocess wall time, its startup (that wall
  minus the time the test framework reported), the step's CPU time per subprocess wall second
  and its execution outside the subprocess; a retrieval's service wall and thread CPU time, CPU
  per wall second and execution outside the service.
- Host PSI (5) on the step's clock: the `some` stall fraction from the latest total at or before
  `start - 1 s` to the earliest at or after the start; the peak stall fraction over consecutive
  totals whose interval overlaps `[start - 0.5 s, finish + 0.25 s]`; the latest `avg10` at or
  before the start; the maximum `avg10` over `[start - 1 s, finish + 0.25 s]` (or the latest
  before it); and that latest `avg10` minus the run's first.
- Within-run ratios (7): a value divided by the median of the same value over EARLIER steps of
  the history: per-token output and prompt seconds, client outside server, server unattributed
  and load seconds (earlier model calls with a value), test subprocess wall seconds (earlier test
  runs), and execution seconds (earlier steps with the same step type and step-id prefix, the
  text before the first "-").

The history is, per clock, the run's executed (started) steps that are not `other` and ended
`completed` or `failed`, ordered by submission tick (then step_id), among the steps with a valid
terminal row: ticks of different clocks are never compared or subtracted, so a step's gap and
ratios read only earlier steps on its own clock. An `other` step (such as the run's root) and a
step that never started have no v5 feature, as in the study, so they read no reading. Only readings with availability `measured` are used, and a (clock, metric) stream reported
by more than one resource or service is ambiguous and gives no value, as for step-features-v2's
counters. Every value is null, never zero, when an operand is missing, a denominator is zero,
there is no earlier value or the median is not above zero, or the step type does not apply.
Nothing outside the run (a baseline, a label, the worker count, the experiment) is read.

Live, an executed step that is not `other` may still change while (a) a GPU or host PSI avg10
stream on its clock has no reading at or after `finish + 0.25 s` yet, or the host PSI total
stream none strictly after it (the peak stall reads the interval that starts at the window's
end), or (b) a step on its clock submitted earlier, not `other`, has no terminal applied event
yet; such rows are listed in `open_bracket_step_ids` so a scorer waits. A step whose earlier
submission is ingested only after the step was scored cannot be seen by (b): agent-runner submits
steps on one thread and delivers records in order, so it never does this, and for any other
producer the audit at the run's close notices the changed history. `context_sample_ids`,
`history_step_count` and `history_sha256` record the readings and earlier steps a row used,
bounded in size, so that audit can tell when its evidence changed.
"""

import hashlib
import json
import statistics
from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass, field
from itertools import groupby
from typing import Annotated, Literal, Self
from uuid import UUID

from agentwatch_sdk.live import (
    Count,
    ResourceSampleFields,
    Seconds,
    StepEventFields,
)
from pydantic import Field, model_validator

from agentwatch_features.live import (
    NANOSECONDS_PER_SECOND,
    PSI_METRIC,
    IncompleteStepError,
    distinct_samples,
)
from agentwatch_features.live_v2 import HOST_PSI_TOTAL_METRIC, NANOSECONDS_PER_MICROSECOND, Rate
from agentwatch_features.live_v3 import (
    FeatureRowsV3,
    FeatureRowV3,
    StepFeaturesV3,
    compute_feature_rows_v3,
)

FEATURE_VERSION_V5 = "step-features-v5"
# The recorded runs sample every 0.25 s; the GPU and peak-PSI windows reach one interval past
# the step's edges so a step shorter than an interval still meets a reading.
WINDOW_MARGIN_NS = 250_000_000
# How far before the start the host PSI stall and avg10 maximum look, and the peak stall.
PSI_LOOKBACK_NS = 1_000_000_000
PSI_PEAK_LOOKBACK_NS = 500_000_000
# A reading taken before a feature's window stands in for it only when it is at most this old at
# the window's start; an older one (a sampler gap, a device gone) is missing, never a stale value
# presented as the step's context. One second keeps every reading "within about one second of
# the step", as FeatureRowV5 states.
MAX_READING_AGE_NS = 1_000_000_000
GPU_UTILIZATION_METRIC = "gpu.nvml.utilization.gpu.v1"
GPU_SM_CLOCK_METRIC = "gpu.nvml.clock.sm_mhz.v1"
GPU_POWER_METRIC = "gpu.nvml.power.usage_watts.v1"
GPU_MEMORY_UTILIZATION_METRIC = "gpu.nvml.utilization.memory.v1"
# Every metric a v5 context feature reads, so every stream a live row may wait for.
CONTEXT_METRICS = (
    GPU_UTILIZATION_METRIC,
    GPU_SM_CLOCK_METRIC,
    GPU_POWER_METRIC,
    GPU_MEMORY_UTILIZATION_METRIC,
    HOST_PSI_TOTAL_METRIC,
    PSI_METRIC,
)
HISTORY_STATES = ("completed", "failed")

# A finite value that may be negative: a difference of two measured durations or ticks.
SignedSeconds = Annotated[float, Field(strict=True, allow_inf_nan=False)]
SignedNumber = Annotated[float, Field(strict=True, allow_inf_nan=False)]

MODEL_FEATURES = (
    "model_output_seconds_per_token",
    "model_prompt_seconds_per_token",
    "model_server_load_seconds",
    "model_server_unattributed_seconds",
    "model_client_outside_server_seconds",
    "model_time_to_first_output_seconds",
    "model_first_output_to_last_chunk_seconds",
    "model_request_offset_seconds",
    "model_output_tokens",
    "model_prompt_tokens",
    "model_runner_overhead_seconds",
)
GPU_FEATURES = (
    "gpu_utilization_mean_percent",
    "gpu_utilization_max_percent",
    "gpu_sm_clock_mean_mhz",
    "gpu_power_mean_watts",
    "gpu_memory_utilization_mean_percent",
)
GAP_FEATURES = ("previous_step_gap_seconds",)
TEST_FEATURES = (
    "test_subprocess_wall_seconds",
    "test_startup_seconds",
    "test_cpu_seconds_per_wall_second",
    "test_outside_subprocess_seconds",
)
RETRIEVAL_FEATURES = (
    "retrieval_service_wall_seconds",
    "retrieval_service_cpu_seconds",
    "retrieval_cpu_seconds_per_wall_second",
    "retrieval_outside_service_seconds",
)
HOST_PSI_FEATURES = (
    "host_psi_stall_fraction_before_start",
    "host_psi_peak_stall_fraction",
    "host_psi_avg10_before_start",
    "host_psi_avg10_max",
    "host_psi_avg10_change_since_run_start",
)
# Each within-run ratio and the per-step value it divides by its run's earlier median.
RUN_RATIO_SOURCES = {
    "model_output_seconds_per_token_to_run_median": "model_output_seconds_per_token",
    "model_prompt_seconds_per_token_to_run_median": "model_prompt_seconds_per_token",
    "model_client_outside_server_seconds_to_run_median": "model_client_outside_server_seconds",
    "model_server_unattributed_seconds_to_run_median": "model_server_unattributed_seconds",
    "model_server_load_seconds_to_run_median": "model_server_load_seconds",
    "test_subprocess_wall_seconds_to_run_median": "test_subprocess_wall_seconds",
    "execution_seconds_to_run_median": "execution_seconds",
}
RUN_RATIO_FEATURES = tuple(RUN_RATIO_SOURCES)
TIMING_FEATURES = (
    *MODEL_FEATURES,
    *GPU_FEATURES,
    *GAP_FEATURES,
    *TEST_FEATURES,
    *RETRIEVAL_FEATURES,
    *HOST_PSI_FEATURES,
    *RUN_RATIO_FEATURES,
)
# Which step type may have each step-own family.
OWN_TIMING_STEP_TYPES = {
    "model_call": (*MODEL_FEATURES, *RUN_RATIO_FEATURES[:5]),
    "tool": (*TEST_FEATURES, "test_subprocess_wall_seconds_to_run_median"),
    "retrieval": RETRIEVAL_FEATURES,
}


class StepFeaturesV5(StepFeaturesV3):
    """Every step-features-v3 input, unchanged and in order, then the 37 v5 inputs."""

    model_output_seconds_per_token: Seconds | None
    model_prompt_seconds_per_token: Seconds | None
    model_server_load_seconds: Seconds | None
    model_server_unattributed_seconds: Seconds | None
    model_client_outside_server_seconds: Seconds | None
    model_time_to_first_output_seconds: Seconds | None
    model_first_output_to_last_chunk_seconds: SignedSeconds | None
    model_request_offset_seconds: Seconds | None
    model_output_tokens: Count | None
    model_prompt_tokens: Count | None
    model_runner_overhead_seconds: SignedSeconds | None
    gpu_utilization_mean_percent: Rate | None
    gpu_utilization_max_percent: Rate | None
    gpu_sm_clock_mean_mhz: Rate | None
    gpu_power_mean_watts: Rate | None
    gpu_memory_utilization_mean_percent: Rate | None
    previous_step_gap_seconds: SignedSeconds | None
    test_subprocess_wall_seconds: Seconds | None
    test_startup_seconds: SignedSeconds | None
    test_cpu_seconds_per_wall_second: Rate | None
    test_outside_subprocess_seconds: SignedSeconds | None
    retrieval_service_wall_seconds: Seconds | None
    retrieval_service_cpu_seconds: Seconds | None
    retrieval_cpu_seconds_per_wall_second: Rate | None
    retrieval_outside_service_seconds: SignedSeconds | None
    host_psi_stall_fraction_before_start: Rate | None
    host_psi_peak_stall_fraction: Rate | None
    host_psi_avg10_before_start: Rate | None
    host_psi_avg10_max: Rate | None
    host_psi_avg10_change_since_run_start: SignedNumber | None
    model_output_seconds_per_token_to_run_median: Rate | None
    model_prompt_seconds_per_token_to_run_median: Rate | None
    model_client_outside_server_seconds_to_run_median: Rate | None
    model_server_unattributed_seconds_to_run_median: Rate | None
    model_server_load_seconds_to_run_median: Rate | None
    test_subprocess_wall_seconds_to_run_median: Rate | None
    execution_seconds_to_run_median: Rate | None


FEATURE_NAMES_V5 = tuple(StepFeaturesV5.model_fields)


def history_entry(step_id: str) -> bytes:
    """One history step's part of `history_digest`: its ID as a JSON string and a newline."""
    return (json.dumps(step_id) + "\n").encode()


def history_digest(step_ids: Iterable[str]) -> str:
    """SHA-256 of the earlier history steps' IDs in history order, each a JSON string followed by
    a newline (UTF-8), so a step's digest extends the one before it."""
    return hashlib.sha256(b"".join(history_entry(step_id) for step_id in step_ids)).hexdigest()


EMPTY_HISTORY_SHA256 = history_digest([])


class FeatureRowV5(FeatureRowV3):
    """A step-features-v5 row: the v3 row plus the context readings and earlier steps it used.

    `context_sample_ids` lists every GPU and host PSI reading that entered a v5 feature, in the
    order the features read them, each once; they lie within about one second of the step, so
    the list is bounded by the step's own length. The earlier steps of the step's history, the
    only steps the previous-step gap and the within-run ratios read, are recorded as their count
    (`history_step_count`) and the SHA-256 of their IDs in history order (`history_sha256`,
    `history_digest`), so a row stays small however long the run. A step that never executed,
    and an `other` step, have none.
    """

    feature_version: Literal["step-features-v5"]
    features: StepFeaturesV5
    context_sample_ids: list[UUID]
    history_step_count: Annotated[int, Field(strict=True, ge=0)]
    history_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]

    @model_validator(mode="after")
    def timing_lineage(self) -> Self:
        if len(self.context_sample_ids) != len(set(self.context_sample_ids)):
            raise ValueError("Context lineage IDs must be unique")
        if self.history_step_count == 0 and self.history_sha256 != EMPTY_HISTORY_SHA256:
            raise ValueError("An empty history has the empty history's digest")
        values = self.features.model_dump()
        if (self.window.started_tick_ns is None or self.step_type == "other") and (
            self.context_sample_ids
            or self.history_step_count
            or any(values[name] is not None for name in TIMING_FEATURES)
        ):
            raise ValueError("A step that never executed, or an other step, has no v5 feature")
        allowed = set(OWN_TIMING_STEP_TYPES.get(self.step_type, ()))
        for features in OWN_TIMING_STEP_TYPES.values():
            for name in features:
                if name not in allowed and values[name] is not None:
                    raise ValueError(f"{name} does not apply to a {self.step_type} step")
        return self


@dataclass(frozen=True)
class Reading:
    tick_ns: int
    value: float
    sample_id: UUID


class Stream:
    """One (clock, metric) stream's measured readings, sorted by unique tick."""

    def __init__(self, readings: list[Reading]):
        self.readings = readings
        self.ticks = [reading.tick_ns for reading in readings]

    def latest_at_or_before(self, tick_ns: int) -> Reading | None:
        index = bisect_right(self.ticks, tick_ns) - 1
        return self.readings[index] if index >= 0 else None

    def earliest_at_or_after(self, tick_ns: int) -> Reading | None:
        index = bisect_left(self.ticks, tick_ns)
        return self.readings[index] if index < len(self.readings) else None

    def between(self, low_ns: int, high_ns: int) -> list[Reading]:
        """The readings with `low <= tick <= high`."""
        return self.readings[bisect_left(self.ticks, low_ns) : bisect_right(self.ticks, high_ns)]


class ContextIndex:
    """A run's GPU and host PSI readings by (clock, metric), from single-source streams only."""

    def __init__(self, samples: list[ResourceSampleFields]):
        streams: dict[tuple[str, str], list[ResourceSampleFields]] = defaultdict(list)
        sources: dict[tuple[str, str], set[tuple[str, str]]] = defaultdict(set)
        for sample in samples:
            if sample.metric in CONTEXT_METRICS:
                key = (sample.clock_id, sample.metric)
                streams[key].append(sample)
                sources[key].add((sample.resource_id, sample.service_id))
        usable = {key: stream for key, stream in streams.items() if len(sources[key]) == 1}
        # distinct_samples allows one reading per source, metric and tick, so a kept stream's
        # ticks are unique.
        self.streams = {
            key: Stream(
                [
                    Reading(sample.tick_ns, float(sample.value), sample.sample_id)
                    for sample in sorted(stream, key=lambda s: s.tick_ns)
                    if sample.availability == "measured" and sample.value is not None
                ]
            )
            for key, stream in usable.items()
        }
        # Each usable stream's latest reading of any availability, for the live wait.
        self.latest_tick = {key: max(s.tick_ns for s in stream) for key, stream in usable.items()}

    def stream(self, clock_id: str, metric: str) -> Stream | None:
        return self.streams.get((clock_id, metric))

    def awaits_reading(self, clock_id: str, window_end_ns: int) -> bool:
        """Whether a usable stream on this clock may still gain a reading the step reads.

        A gauge reads readings at or before the window's end, so it is final once its stream
        has a reading at or after it. The peak stall also reads the interval that starts at a
        host PSI total reading exactly at the window's end, so that stream needs a reading
        strictly after it.
        """
        return any(
            latest <= window_end_ns if metric == HOST_PSI_TOTAL_METRIC else latest < window_end_ns
            for (clock, metric), latest in self.latest_tick.items()
            if clock == clock_id
        )


class Used:
    """The readings a row's context features read, each once, in reading order."""

    def __init__(self) -> None:
        self.sample_ids: list[UUID] = []
        self.seen: set[UUID] = set()

    def add(self, readings: Iterable[Reading]) -> None:
        for reading in readings:
            if reading.sample_id not in self.seen:
                self.seen.add(reading.sample_id)
                self.sample_ids.append(reading.sample_id)


def gauge(
    stream: Stream | None,
    low_ns: int,
    high_ns: int,
    aggregate: Callable[[list[float]], float],
    used: Used,
) -> float | None:
    """`aggregate` of the readings in `[low, high]`, else the latest at or before `low`."""
    if stream is None:
        return None
    readings = stream.between(low_ns, high_ns)
    if not readings:
        before = recent_at_or_before(stream, low_ns)
        readings = [] if before is None else [before]
    if not readings:
        return None
    used.add(readings)
    return float(aggregate([reading.value for reading in readings]))


def recent_at_or_before(stream: Stream, tick_ns: int) -> Reading | None:
    """The latest reading at or before `tick_ns`, unless it is older than MAX_READING_AGE_NS."""
    reading = stream.latest_at_or_before(tick_ns)
    if reading is None or tick_ns - reading.tick_ns > MAX_READING_AGE_NS:
        return None
    return reading


def stall_fraction(start: Reading, end: Reading) -> float | None:
    """A PSI total's gain in microseconds per wall microsecond, or None if it decreased."""
    span_ns = end.tick_ns - start.tick_ns
    gained_usec = end.value - start.value
    if span_ns <= 0 or gained_usec < 0:
        return None
    return gained_usec * NANOSECONDS_PER_MICROSECOND / span_ns


def bracket_stall(stream: Stream | None, low_ns: int, high_ns: int, used: Used) -> float | None:
    """The stall fraction from the latest total at or before `low` to the earliest at or after
    `high` (the study's `bracket_rate`)."""
    if stream is None:
        return None
    start, end = recent_at_or_before(stream, low_ns), stream.earliest_at_or_after(high_ns)
    if start is None or end is None:
        return None
    fraction = stall_fraction(start, end)
    if fraction is not None:
        used.add((start, end))
    return fraction


def peak_stall(stream: Stream | None, low_ns: int, high_ns: int, used: Used) -> float | None:
    """The largest stall fraction over consecutive totals whose interval overlaps `[low, high]`
    (the study's `peak_rate`); intervals with a decrease or no span are skipped."""
    if stream is None:
        return None
    peak, pairs = None, []
    readings = stream.readings
    # Consecutive pairs (i, i + 1) overlap [low, high] when reading i + 1 is at or after low and
    # reading i at or before high; both bounds are found by binary search.
    first = max(bisect_left(stream.ticks, low_ns) - 1, 0)
    last = min(bisect_right(stream.ticks, high_ns), len(readings) - 1)
    for start, end in zip(readings[first:last], readings[first + 1 : last + 1], strict=True):
        fraction = stall_fraction(start, end)
        if fraction is None:
            continue
        pairs.extend((start, end))
        peak = fraction if peak is None else max(peak, fraction)
    used.add(pairs)
    return peak


def latest_value(stream: Stream | None, tick_ns: int, used: Used) -> float | None:
    reading = None if stream is None else recent_at_or_before(stream, tick_ns)
    if reading is None:
        return None
    used.add((reading,))
    return reading.value


def ratio(numerator: float | None, denominator: float | None) -> float | None:
    """numerator / denominator, or None when either is missing or the denominator is zero."""
    if numerator is None or denominator is None or denominator == 0:
        return None
    return numerator / denominator


def difference(left: float | None, right: float | None) -> float | None:
    return None if left is None or right is None else left - right


def model_features(step: StepEventFields, execution: float | None) -> dict[str, object]:
    """The model server family, from the call's own terminal-event timing."""
    timing = step.model_call_timing
    if timing is None:
        return dict.fromkeys(MODEL_FEATURES)
    request = timing.request_tick_ns
    return {
        "model_output_seconds_per_token": ratio(timing.output_eval_seconds, timing.output_tokens),
        "model_prompt_seconds_per_token": ratio(timing.prompt_eval_seconds, timing.prompt_tokens),
        "model_server_load_seconds": timing.server_load_seconds,
        "model_server_unattributed_seconds": timing.server_unattributed_seconds,
        "model_client_outside_server_seconds": timing.client_outside_server_seconds,
        "model_time_to_first_output_seconds": timing.time_to_first_output_seconds,
        "model_first_output_to_last_chunk_seconds": difference(
            timing.time_to_last_chunk_seconds, timing.time_to_first_output_seconds
        ),
        # The contract keeps the request tick within the step's execution.
        "model_request_offset_seconds": None
        if request is None
        else (request - step.started_tick_ns) / NANOSECONDS_PER_SECOND,
        "model_output_tokens": timing.output_tokens,
        "model_prompt_tokens": timing.prompt_tokens,
        "model_runner_overhead_seconds": difference(execution, timing.client_wall_seconds),
    }


def sub_timing_features(
    step: StepEventFields, execution: float | None, cpu: float | None
) -> dict[str, object]:
    """The test-run and retrieval families, from the step's own terminal-event timing."""
    values: dict[str, object] = dict.fromkeys((*TEST_FEATURES, *RETRIEVAL_FEATURES))
    test = step.test_run_timing
    if test is not None:
        wall = test.subprocess_wall_seconds
        values |= {
            "test_subprocess_wall_seconds": wall,
            "test_startup_seconds": difference(wall, test.reported_test_seconds),
            "test_cpu_seconds_per_wall_second": ratio(cpu, wall),
            "test_outside_subprocess_seconds": difference(execution, wall),
        }
    retrieval = step.retrieval_timing
    if retrieval is not None:
        wall = retrieval.service_wall_seconds
        values |= {
            "retrieval_service_wall_seconds": wall,
            "retrieval_service_cpu_seconds": retrieval.service_thread_cpu_seconds,
            "retrieval_cpu_seconds_per_wall_second": ratio(
                retrieval.service_thread_cpu_seconds, wall
            ),
            "retrieval_outside_service_seconds": difference(execution, wall),
        }
    return values


def context_features(
    step: StepEventFields, index: ContextIndex, used: Used
) -> dict[str, float | None]:
    """The GPU and host PSI families on the step's clock (an executed step only)."""
    start, finish, clock = step.started_tick_ns, step.finished_tick_ns, step.clock_id
    low, high = start - WINDOW_MARGIN_NS, finish + WINDOW_MARGIN_NS
    mean = statistics.fmean
    utilization = index.stream(clock, GPU_UTILIZATION_METRIC)
    psi_total = index.stream(clock, HOST_PSI_TOTAL_METRIC)
    avg10 = index.stream(clock, PSI_METRIC)
    values = {
        "gpu_utilization_mean_percent": gauge(utilization, low, high, mean, used),
        "gpu_utilization_max_percent": gauge(utilization, low, high, max, used),
        "gpu_sm_clock_mean_mhz": gauge(
            index.stream(clock, GPU_SM_CLOCK_METRIC), low, high, mean, used
        ),
        "gpu_power_mean_watts": gauge(index.stream(clock, GPU_POWER_METRIC), low, high, mean, used),
        "gpu_memory_utilization_mean_percent": gauge(
            index.stream(clock, GPU_MEMORY_UTILIZATION_METRIC), low, high, mean, used
        ),
        "host_psi_stall_fraction_before_start": bracket_stall(
            psi_total, start - PSI_LOOKBACK_NS, start, used
        ),
        "host_psi_peak_stall_fraction": peak_stall(
            psi_total, start - PSI_PEAK_LOOKBACK_NS, high, used
        ),
    }
    before = latest_value(avg10, start, used)
    first = None
    if before is not None and avg10 is not None:
        first = avg10.readings[0]
        used.add((first,))
    values |= {
        "host_psi_avg10_before_start": before,
        "host_psi_avg10_max": gauge(avg10, start - PSI_LOOKBACK_NS, high, max, used),
        "host_psi_avg10_change_since_run_start": None if first is None else before - first.value,
    }
    return values


def reads_v5(step: StepEventFields) -> bool:
    """Whether a step has v5 features: it executed and is not `other` (the study's steps)."""
    return step.started_tick_ns is not None and step.step_type != "other"


def history_orders(steps: Iterable[StepEventFields]) -> list[list[StepEventFields]]:
    """The run's histories, one per clock: executed, non-`other` steps that ended completed or
    failed, by submission tick, then step_id. Ticks of different clocks are never compared."""
    by_clock: dict[str, list[StepEventFields]] = defaultdict(list)
    for step in steps:
        if step.state in HISTORY_STATES and reads_v5(step):
            by_clock[step.clock_id].append(step)
    return [sorted(members, key=history_key) for _, members in sorted(by_clock.items())]


def history_key(step: StepEventFields) -> tuple[int, str]:
    return (step.submitted_tick_ns, step.step_id)


def run_ratio_key(name: str, step: StepEventFields) -> str:
    """The history a ratio compares with: per feature, and for execution seconds per step type
    and step-id prefix."""
    if name != "execution_seconds_to_run_median":
        return name
    return f"{name}:{step.step_type}:{step.step_id.split('-')[0]}"


@dataclass(frozen=True)
class HistoryFeatures:
    values: dict[str, float | None]
    step_count: int  # earlier steps of the history
    step_sha256: str  # history_digest of their IDs


def history_features(
    order: list[StepEventFields], own: dict[str, dict[str, object]]
) -> dict[str, HistoryFeatures]:
    """The previous-step gap and within-run ratios of every step in one clock's history.

    `own` holds each step's step-own values (its model, test and execution seconds). A ratio's
    history keeps only earlier values that exist; a median that is not above zero gives null,
    never an infinite ratio.
    """
    found: dict[str, HistoryFeatures] = {}
    earlier: dict[str, list[float]] = defaultdict(list)
    previous: StepEventFields | None = None
    digest = hashlib.sha256()
    for position, step in enumerate(order):
        values: dict[str, float | None] = {
            "previous_step_gap_seconds": None
            if previous is None
            else (step.submitted_tick_ns - previous.finished_tick_ns) / NANOSECONDS_PER_SECOND
        }
        for name, source in RUN_RATIO_SOURCES.items():
            key, value = run_ratio_key(name, step), own[step.step_id][source]
            history = earlier[key]
            median = statistics.median(history) if history else None
            values[name] = (
                value / median if value is not None and median is not None and median > 0 else None
            )
            if value is not None:
                history.append(float(value))
        found[step.step_id] = HistoryFeatures(values, position, digest.hexdigest())
        digest.update(history_entry(step.step_id))
        previous = step
    return found


@dataclass(frozen=True)
class FeatureRowsV5:
    """As `FeatureRowsV3`, with step-features-v5 rows.

    `open_bracket_step_ids` adds to v3's the executed steps whose context window may still gain
    a reading, and the steps of the history behind a step that has not ended yet.
    """

    rows: list[FeatureRowV5]
    incomplete_step_ids: list[str]
    invalid_step_ids: list[str] = field(default_factory=list)
    open_bracket_step_ids: list[str] = field(default_factory=list)

    def only(self, step_ids: Iterable[str]) -> "FeatureRowsV5":
        """The same result limited to `step_ids`."""
        wanted = set(step_ids)
        return FeatureRowsV5(
            [row for row in self.rows if row.step_id in wanted],
            [step for step in self.incomplete_step_ids if step in wanted],
            [step for step in self.invalid_step_ids if step in wanted],
            [step for step in self.open_bracket_step_ids if step in wanted],
        )


def latest_events(events: Iterable[StepEventFields]) -> dict[str, StepEventFields]:
    ordered = sorted(events, key=lambda event: (event.step_id, event.sequence))
    return {
        step_id: list(history)[-1]
        for step_id, history in groupby(ordered, key=lambda event: event.step_id)
    }


def extend_row(
    row: FeatureRowV3,
    step: StepEventFields,
    index: ContextIndex,
    history: HistoryFeatures | None,
    own: dict[str, object],
) -> FeatureRowV5:
    """The v5 row of a v3 row: its envelope and features unchanged, plus the v5 features.

    `step` is the step's latest applied event; `own` its step-own values (`step_own_values`).
    """
    used = Used()
    values: dict[str, object] = dict.fromkeys(TIMING_FEATURES)
    if reads_v5(step):
        values |= {
            name: own[name] for name in (*MODEL_FEATURES, *TEST_FEATURES, *RETRIEVAL_FEATURES)
        }
        values |= context_features(step, index, used)
        if history is not None:
            values |= history.values
    envelope = {name: getattr(row, name) for name in FeatureRowV3.model_fields}
    return FeatureRowV5(
        **envelope
        | {
            "feature_version": FEATURE_VERSION_V5,
            "features": StepFeaturesV5(**row.features.model_dump(), **values),
            "context_sample_ids": used.sample_ids,
            "history_step_count": 0 if history is None else history.step_count,
            "history_sha256": EMPTY_HISTORY_SHA256 if history is None else history.step_sha256,
        }
    )


def step_own_values(row: FeatureRowV3, step: StepEventFields) -> dict[str, object]:
    """A step's model, test and retrieval values and its execution seconds; all null for a
    step that never executed."""
    execution, cpu = row.features.execution_seconds, row.features.cpu_seconds
    if row.window.started_tick_ns is None:
        values: dict[str, object] = dict.fromkeys(
            (*MODEL_FEATURES, *TEST_FEATURES, *RETRIEVAL_FEATURES)
        )
    else:
        values = model_features(step, execution) | sub_timing_features(step, execution, cpu)
    return values | {"execution_seconds": execution}


def awaits_history(step: StepEventFields, unfinished: list[StepEventFields]) -> bool:
    """Whether a step on this step's clock submitted before it, not `other`, has not ended yet."""
    return any(
        other.step_type != "other"
        and other.clock_id == step.clock_id
        and history_key(other) < history_key(step)
        for other in unfinished
    )


def compute_feature_rows_v5(
    events: Iterable[StepEventFields],
    samples: Iterable[ResourceSampleFields],
    declared_interval_seconds: float | None,
    *,
    isolate_invalid_steps: bool = False,
    step_ids: Collection[str] | None = None,
) -> FeatureRowsV5:
    """Rows for every terminal step of one run, or only for `step_ids`; arguments and errors as
    `compute_feature_rows`.

    `events` must be every applied event of the run, not only the wanted steps': the gap and the
    within-run ratios read earlier steps. The v3 rows of every terminal step are computed first
    (the history reads their execution and CPU seconds, and a step whose v3 row is invalid is not
    part of it), so every v3 feature, lineage and status is exactly v3's; only the wanted rows are
    extended to v5, so a wanted row's values do not depend on which other steps are wanted. A
    live pass therefore costs one v3 pass over the whole run, and a run's passes grow with the
    square of its step count. Recorded runs have at most 15 steps, where a one-step pass takes
    under 10 ms (2026-12-06, the four longest journals of the steps-v1.7 evidence store).
    A row whose v5 features fail validation raises
    `ValueError`, or with `isolate_invalid_steps` is listed in `invalid_step_ids`.
    """
    events, samples = list(events), list(samples)
    base: FeatureRowsV3 = compute_feature_rows_v3(
        events, samples, declared_interval_seconds, isolate_invalid_steps=isolate_invalid_steps
    )
    if not base.rows:
        return FeatureRowsV5([], base.incomplete_step_ids, base.invalid_step_ids)
    index = ContextIndex(distinct_samples(samples, base.rows[0].run_id))
    latest = latest_events(events)
    rows_by_id = {row.step_id: row for row in base.rows}
    orders = history_orders(latest[step_id] for step_id in rows_by_id)
    # Step-own values of every history step, which the ratios read; a wanted step outside the
    # history computes its own when it is extended.
    own = {
        step.step_id: step_own_values(rows_by_id[step.step_id], step)
        for order in orders
        for step in order
    }
    history: dict[str, HistoryFeatures] = {}
    for order in orders:
        history |= history_features(order, own)
    unfinished = [latest[step_id] for step_id in base.incomplete_step_ids]
    waiting = set(base.open_bracket_step_ids)
    wanted = None if step_ids is None else set(step_ids)
    rows, invalid, open_brackets = [], list(base.invalid_step_ids), []
    for row in base.rows:
        if wanted is not None and row.step_id not in wanted:
            continue
        step = latest[row.step_id]
        try:
            own_values = own.get(row.step_id) or step_own_values(row, step)
            rows.append(extend_row(row, step, index, history.get(row.step_id), own_values))
        except ValueError:
            if not isolate_invalid_steps:
                raise
            invalid.append(row.step_id)
            continue
        finished = row.window.finished_tick_ns
        # Only a step with v5 features reads context or history, so only it waits for them; a
        # step that never started or an `other` step waits only as its v3 row does.
        if (
            row.step_id in waiting
            or (
                reads_v5(step)
                and finished is not None
                and index.awaits_reading(row.window.clock_id, finished + WINDOW_MARGIN_NS)
            )
            or (row.step_id in history and awaits_history(step, unfinished))
        ):
            open_brackets.append(row.step_id)
    return FeatureRowsV5(rows, base.incomplete_step_ids, sorted(invalid), open_brackets)


def compute_feature_row_v5(
    events: Iterable[StepEventFields],
    samples: Iterable[ResourceSampleFields],
    declared_interval_seconds: float | None,
    *,
    step_id: str,
) -> FeatureRowV5:
    """One step's `step-features-v5` row from every applied event of its run.

    Unlike the earlier versions' single-step functions, it needs the whole run's events, since
    the gap and the within-run ratios read earlier steps. Raises `IncompleteStepError` when the
    step has not ended, and `ValueError` when its evidence is invalid or absent.
    """
    computed = compute_feature_rows_v5(events, samples, declared_interval_seconds)
    if step_id in computed.incomplete_step_ids:
        raise IncompleteStepError(f"Step {step_id!r} has not ended")
    for row in computed.rows:
        if row.step_id == step_id:
            return row
    raise ValueError(f"No applied events of step {step_id!r}")
