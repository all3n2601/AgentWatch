"""`step-features-v2`: step-features-v1 plus cumulative CPU counters bracketing each step.

ADR 0020 (docs/adr/0020-step-features-v2-bracketing-cpu-counters.md). Every step-features-v1
feature is computed by `agentwatch_features.live`, unchanged; this module only appends four
features read from the counters the agent samples beside the v1 metrics. A short step usually
finishes between two 0.25 s samples, so no sample falls inside its window and v1 has no CPU
reading for it. A cumulative counter needs no sample inside the window: its readings just
before the start and just after the finish bound the work done across the whole step.

For each counter metric, on the step's clock, the bracket is the latest reading with
`tick_ns <= started_tick_ns` and the earliest reading with `tick_ns >= finished_tick_ns`. A
reading exactly at the start belongs to the step's window in v1 (`[start, finish)`), so it is
the start reading; a reading exactly at the finish opens the next window in v1, and as a
point-in-time counter value it is also this step's end reading. Consecutive steps therefore
share boundary readings, and their bracket windows tile time without overlapping.

Readings are matched by clock domain and metric only, never by the step's resource: these
counters are host-wide (`cpu.psi.some.total_usec.v1`) or describe the runner's own cgroup, and
the agent attaches them to its tool host, so model-call and retrieval steps get them too. A
metric reported by more than one resource or service in a clock domain is ambiguous (two
cgroups would be mixed), so it gives no value in that domain.
"""

from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from itertools import pairwise
from typing import Annotated, Literal, Self
from uuid import UUID

from agentwatch_sdk.live import ResourceSampleFields, StepEventFields
from pydantic import Field, model_validator

from agentwatch_features.live import (
    NANOSECONDS_PER_SECOND,
    FeatureRow,
    PositiveSeconds,
    StepFeatures,
    compute_feature_row,
    compute_feature_rows,
    distinct_samples,
)

FEATURE_VERSION_V2 = "step-features-v2"
HOST_PSI_TOTAL_METRIC = "cpu.psi.some.total_usec.v1"
CGROUP_PSI_TOTAL_METRIC = "cpu.cgroup.psi.some.total_usec.v1"
CGROUP_USAGE_METRIC = "cpu.cgroup.usage_usec.v1"
# Bracketed in this order; the row's counter_sample_ids follow it.
COUNTER_METRICS = (HOST_PSI_TOTAL_METRIC, CGROUP_PSI_TOTAL_METRIC, CGROUP_USAGE_METRIC)
NANOSECONDS_PER_MICROSECOND = 1_000
# A finite, non-negative rate. No upper bound is asserted: a stall fraction above 1 can only
# come from the kernel counter itself or from the few microseconds between a sample's tick
# and its read, and the value is kept as measured rather than clipped.
Rate = Annotated[float, Field(strict=True, ge=0, allow_inf_nan=False)]
# The features each counter metric produces, in COUNTER_METRICS order.
COUNTER_FEATURES = ("cpu_psi_stall_fraction", "cgroup_psi_stall_fraction", "cgroup_cpu_usage_rate")
# How long a live scorer waits for a step's closing counter reading, in the run's declared
# sampling intervals past the step's finish. The limit advances only on readings from the
# counter's own source (its resource and service) on the step's clock: the agent reads a
# resource's counters and its other CPU metrics in one probe, at one tick, so a round that is
# late (as rounds are under CPU contention) delays the counter and the readings that advance
# the limit alike, and cannot cut a contended step off early. Three rounds of that source past
# the finish without the counter means the source still reports but has stopped this metric.
# Three, not one, because a round's records can be delivered in two batches and a third-party
# sampler may read its metrics at different ticks. A source that stops entirely does not
# advance the limit, so its steps wait until the run closes; so does every step of a run that
# declares no sampling interval, since nothing bounds the wait in intervals.
CLOSING_READING_WAIT_INTERVALS = 3


class StepFeaturesV2(StepFeatures):
    """Every step-features-v1 input, unchanged and in order, then the four counter inputs."""

    cpu_psi_stall_fraction: Rate | None
    cgroup_psi_stall_fraction: Rate | None
    cgroup_cpu_usage_rate: Rate | None
    cpu_window_seconds: PositiveSeconds | None

    @model_validator(mode="after")
    def window_with_psi(self) -> Self:
        if (self.cpu_window_seconds is None) != (self.cpu_psi_stall_fraction is None):
            raise ValueError("cpu_window_seconds is the bracket of cpu_psi_stall_fraction")
        return self


FEATURE_NAMES_V2 = tuple(StepFeaturesV2.model_fields)


class FeatureRowV2(FeatureRow):
    """A step-features-v2 row: the v1 envelope plus the bracketing counter readings used.

    `counter_sample_ids` lists, per metric with a value and in COUNTER_METRICS order, the start
    and end readings of its bracket. They are separate from `source_sample_ids`, which keep
    their v1 meaning (samples inside the step window).
    """

    feature_version: Literal["step-features-v2"]
    features: StepFeaturesV2
    counter_sample_ids: list[UUID]

    @model_validator(mode="after")
    def counter_lineage(self) -> Self:
        if len(self.counter_sample_ids) != len(set(self.counter_sample_ids)):
            raise ValueError("Counter lineage IDs must be unique")
        measured = sum(getattr(self.features, name) is not None for name in COUNTER_FEATURES)
        if len(self.counter_sample_ids) != 2 * measured:
            raise ValueError("Each counter feature needs its two bracketing readings")
        if self.window.started_tick_ns is None and measured:
            raise ValueError("A step without an executed window has no counter bracket")
        return self


@dataclass(frozen=True)
class CounterBracket:
    start: ResourceSampleFields
    end: ResourceSampleFields
    gained_usec: float  # end value - start value; never negative

    @property
    def window_ns(self) -> int:
        return self.end.tick_ns - self.start.tick_ns

    def rate(self) -> float:
        """Counter microseconds gained per wall microsecond across the bracket."""
        return self.gained_usec * NANOSECONDS_PER_MICROSECOND / self.window_ns


class CounterIndex:
    """A run's counter readings by (clock domain, metric), sorted by tick.

    Built once per run so each bracket is two binary searches. A (clock, metric) stream with
    more than one resource/service source is dropped: its readings are not one counter.
    """

    def __init__(self, samples: list[ResourceSampleFields]):
        streams: dict[tuple[str, str], list[ResourceSampleFields]] = defaultdict(list)
        sources: dict[tuple[str, str], set[tuple[str, str]]] = defaultdict(set)
        for sample in samples:
            if sample.metric in COUNTER_METRICS:
                key = (sample.clock_id, sample.metric)
                streams[key].append(sample)
                sources[key].add((sample.resource_id, sample.service_id))
        # One source per stream, and distinct_samples allows one reading per source and tick,
        # so the ticks of a kept stream are unique.
        self.streams = {
            key: sorted(stream, key=lambda s: s.tick_ns)
            for key, stream in streams.items()
            if len(sources[key]) == 1
        }
        self.ticks = {key: [s.tick_ns for s in stream] for key, stream in self.streams.items()}
        # Each usable (single-source) stream's source and latest reading, of any availability.
        # A stream dropped as ambiguous never gives a bracket, so it is not here.
        self.stream_source = {key: next(iter(sources[key])) for key in self.streams}
        # How far each source's readings on each clock have reached, over every metric.
        self.source_reached: dict[tuple[str, str, str], int] = {}
        for sample in samples:
            source = (sample.clock_id, sample.resource_id, sample.service_id)
            reached = self.source_reached.get(source)
            if reached is None or sample.tick_ns > reached:
                self.source_reached[source] = sample.tick_ns

    def awaits_closing_reading(
        self, clock_id: str, finished_tick_ns: int, wait_ns: int | None
    ) -> bool:
        """Whether a usable counter stream on this clock has no reading at or after the finish
        yet, while its own source has not reported `wait_ns` past the finish.

        Such a step's bracket can still close: a reading taken after the finish may not have
        arrived. A clock with no usable counter stream never waits. Once the stream's source
        has a reading of any metric `wait_ns` past the finish, the counter is taken as stopped
        and is no longer waited for. With `wait_ns` None (no declared sampling interval) the
        stream is waited for until the run closes.
        """
        for key, ticks in self.ticks.items():
            if key[0] != clock_id or ticks[-1] >= finished_tick_ns:
                continue
            if wait_ns is None:
                return True
            resource, service = self.stream_source[key]
            reached = self.source_reached[(clock_id, resource, service)]
            if reached < finished_tick_ns + wait_ns:
                return True
        return False

    def bracket(
        self, clock_id: str, metric: str, started_tick_ns: int, finished_tick_ns: int
    ) -> CounterBracket | None:
        """The measured readings bounding `[started, finished]`, or None if the gain is unknown.

        None when a bounding reading is absent or not measured, when any reading between them
        is not measured, when the counter decreases anywhere in the bracket (a reset), or when
        the bracket has zero length (both bounds are one reading at the step's only tick).
        """
        key = (clock_id, metric)
        if key not in self.streams:
            return None
        return bracket_stream(self.ticks[key], self.streams[key], started_tick_ns, finished_tick_ns)


def bracket_stream(
    ticks: list[int],
    stream: list[ResourceSampleFields],
    started_tick_ns: int,
    finished_tick_ns: int,
) -> CounterBracket | None:
    """The bracket of `[started, finished]` in one counter's readings, sorted by unique tick.

    The latest reading at or before the start and the earliest at or after the finish, with
    the null rules of `CounterIndex.bracket`.
    """
    before = bisect_right(ticks, started_tick_ns) - 1
    after = bisect_left(ticks, finished_tick_ns)
    if before < 0 or after == len(ticks):
        return None
    readings = stream[before : after + 1]
    values = [
        reading.value
        for reading in readings
        if reading.availability == "measured" and reading.value is not None
    ]
    if len(values) != len(readings):
        return None
    if any(later < earlier for earlier, later in pairwise(values)):
        return None
    bracket = CounterBracket(readings[0], readings[-1], values[-1] - values[0])
    return bracket if bracket.window_ns > 0 else None


def extend_row(row: FeatureRow, index: CounterIndex) -> FeatureRowV2:
    """The v2 row of a v1 row: its envelope and features unchanged, plus the counter features."""
    window = row.window
    brackets: dict[str, CounterBracket | None] = dict.fromkeys(COUNTER_METRICS)
    if window.started_tick_ns is not None and window.finished_tick_ns is not None:
        for metric in COUNTER_METRICS:
            brackets[metric] = index.bracket(
                window.clock_id, metric, window.started_tick_ns, window.finished_tick_ns
            )
    rates = {
        name: None if bracket is None else bracket.rate()
        for name, bracket in zip(COUNTER_FEATURES, brackets.values(), strict=True)
    }
    host = brackets[HOST_PSI_TOTAL_METRIC]
    counter_sample_ids = [
        reading.sample_id
        for bracket in brackets.values()
        if bracket is not None
        for reading in (bracket.start, bracket.end)
    ]
    envelope = {name: getattr(row, name) for name in FeatureRow.model_fields}
    return FeatureRowV2(
        **envelope
        | {
            "feature_version": FEATURE_VERSION_V2,
            "features": StepFeaturesV2(
                **row.features.model_dump(),
                **rates,
                cpu_window_seconds=None
                if host is None
                else host.window_ns / NANOSECONDS_PER_SECOND,
            ),
            "counter_sample_ids": counter_sample_ids,
        }
    )


@dataclass(frozen=True)
class FeatureRowsV2:
    """As `FeatureRows`, with step-features-v2 rows.

    `open_bracket_step_ids` lists the rows whose counter brackets may still close: a usable
    counter stream is read on the step's clock, but no reading at or after the step's finish has
    arrived yet, and the stream's own source has not reported CLOSING_READING_WAIT_INTERVALS
    declared sampling intervals past the finish, so the row's counter features may be null only
    for now. A live scorer waits for those steps, at most until the run closes; an offline reader
    of a whole journal has every reading there will ever be. With no declared interval, a step
    waits for the reading until the run closes.
    """

    rows: list[FeatureRowV2]
    incomplete_step_ids: list[str]
    invalid_step_ids: list[str] = field(default_factory=list)
    open_bracket_step_ids: list[str] = field(default_factory=list)


def compute_feature_row_v2(
    events: Iterable[StepEventFields],
    samples: Iterable[ResourceSampleFields],
    declared_interval_seconds: float | None,
) -> FeatureRowV2:
    """One step's `step-features-v2` row; arguments and errors as `compute_feature_row`."""
    samples = list(samples)
    row = compute_feature_row(events, samples, declared_interval_seconds)
    return extend_row(row, CounterIndex(distinct_samples(samples, row.run_id)))


def compute_feature_rows_v2(
    events: Iterable[StepEventFields],
    samples: Iterable[ResourceSampleFields],
    declared_interval_seconds: float | None,
    *,
    isolate_invalid_steps: bool = False,
) -> FeatureRowsV2:
    """Rows for every terminal step of one run; arguments and errors as `compute_feature_rows`.

    The v1 rows are computed first, so every v1 feature, lineage and status is exactly v1's.
    A row whose counter features fail validation (such as a counter gain too large for a
    finite rate) raises `ValueError`, or with `isolate_invalid_steps` is listed in
    `invalid_step_ids` like any other step with invalid evidence.
    """
    samples = list(samples)
    base = compute_feature_rows(
        events, samples, declared_interval_seconds, isolate_invalid_steps=isolate_invalid_steps
    )
    if not base.rows:
        return FeatureRowsV2([], base.incomplete_step_ids, base.invalid_step_ids)
    index = CounterIndex(distinct_samples(samples, base.rows[0].run_id))
    wait_ns = (
        None
        if declared_interval_seconds is None
        else round(
            CLOSING_READING_WAIT_INTERVALS * declared_interval_seconds * NANOSECONDS_PER_SECOND
        )
    )
    rows, invalid, open_brackets = [], list(base.invalid_step_ids), []
    for row in base.rows:
        try:
            rows.append(extend_row(row, index))
        except ValueError:
            if not isolate_invalid_steps:
                raise
            invalid.append(row.step_id)
            continue
        finished = row.window.finished_tick_ns
        if finished is not None and index.awaits_closing_reading(
            row.window.clock_id, finished, wait_ns
        ):
            open_brackets.append(row.step_id)
    return FeatureRowsV2(rows, base.incomplete_step_ids, sorted(invalid), open_brackets)
