"""`step-features-v3`: step-features-v2 plus the model server's cgroup CPU stall per model call.

ADR 0022 (docs/adr/0022-step-features-v3-model-server-cpu-stall.md). Every step-features-v2
feature is computed by `agentwatch_features.live_v2`, unchanged; this module only appends two
features. During a model call the runner's cgroup is idle and the slowed work runs in the model
server's container, so v2's counters cannot see CPU contention there. From agent-runner-v6 the
runner reads the model server container's cgroup PSI totals (`some` and `full`, cumulative
microseconds) just before each model call starts and just after it ends, as ResourceSamples of
the call's own inference resource.

For each of the two metrics, a model call's bracket is found with v2's rule
(`live_v2.bracket_stream`) among the readings of the step's own resource, service and clock:
the latest reading at or before the start and the earliest at or after the finish, every
reading in between measured and the counter never decreasing, with a nonzero span. Two checks
then tie both readings to this call, because the runner takes them right at its edges: the
start reading is not older than the step's submission, and neither reading is more than
`MAX_EDGE_GAP_NS` from the edge it bounds. Otherwise the value is null: a reading of another
call is never used. Each feature is the counter's gain divided by the bracket span in
microseconds.

Each reading's tick is the midpoint of its read, and the runner records the read's duration
(`inference.server_cgroup.read_seconds.v1`) at the same tick, so each total is within half that
duration of its tick. Declared before any reading was recorded (ADR 0022): a bracket is used
only when both durations are measured and together at most `MAX_READ_SHARE_OF_SPAN` of its
span, and a fraction above `1 + STALL_FRACTION_TOLERANCE`, which read timing within that share
cannot produce, is null rather than kept.

Values are null, never zero, for every step that is not a model call, for model calls from
runners that took no such readings (every journal before agent-runner-v6, and runs without a
cgroup reader), and wherever a reading is missing, not measured (an unreachable reader, a
container restarted during the call, a kernel without `full`), reset or too far from its
edge, read too slowly against its span, or gives an impossible fraction. A journal without
these readings therefore still yields a v3 row for every step that
has a v2 row.
"""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from itertools import groupby
from typing import Literal, Self
from uuid import UUID

from agentwatch_sdk.live import ResourceSampleFields, StepEventFields
from pydantic import model_validator

from agentwatch_features.live import NANOSECONDS_PER_SECOND, distinct_samples
from agentwatch_features.live_v2 import (
    CounterBracket,
    FeatureRowV2,
    Rate,
    StepFeaturesV2,
    bracket_stream,
    compute_feature_row_v2,
    compute_feature_rows_v2,
)

FEATURE_VERSION_V3 = "step-features-v3"
SERVER_PSI_SOME_METRIC = "inference.server_cgroup.cpu.psi.some.total_usec.v1"
SERVER_PSI_FULL_METRIC = "inference.server_cgroup.cpu.psi.full.total_usec.v1"
# Bracketed in this order; the row's model_server_sample_ids follow it.
SERVER_METRICS = (SERVER_PSI_SOME_METRIC, SERVER_PSI_FULL_METRIC)
SERVER_FEATURES = ("model_server_psi_stall_fraction", "model_server_psi_full_stall_fraction")
SERVER_READ_SECONDS_METRIC = "inference.server_cgroup.read_seconds.v1"
# Declared with agent-runner-v6 before any reading was recorded; the runner's coverage report
# (`agentwatch_agent.model_server_cgroup`) applies the same two bounds.
MAX_READ_SHARE_OF_SPAN = 0.10
STALL_FRACTION_TOLERANCE = 0.05
# The runner reads within a 0.2 s timeout right before the start tick and right after the
# finish tick; a reading further than this from the edge it bounds was not taken for the call.
MAX_EDGE_GAP_NS = 1_000_000_000

Target = tuple[str, str, str]  # (resource_id, service_id, clock_id)


class StepFeaturesV3(StepFeaturesV2):
    """Every step-features-v2 input, unchanged and in order, then the model server's stall."""

    model_server_psi_stall_fraction: Rate | None
    model_server_psi_full_stall_fraction: Rate | None


FEATURE_NAMES_V3 = tuple(StepFeaturesV3.model_fields)


class FeatureRowV3(FeatureRowV2):
    """A step-features-v3 row: the v2 row plus the model server readings it used.

    `model_server_sample_ids` lists, per model server feature with a value and in
    SERVER_METRICS order, its start and end readings, then (once, when any feature has a value)
    the start and end reads' durations; `counter_sample_ids` and `source_sample_ids` keep their
    v2 meanings.
    """

    feature_version: Literal["step-features-v3"]
    features: StepFeaturesV3
    model_server_sample_ids: list[UUID]

    @model_validator(mode="after")
    def model_server_lineage(self) -> Self:
        if len(self.model_server_sample_ids) != len(set(self.model_server_sample_ids)):
            raise ValueError("Model server lineage IDs must be unique")
        measured = sum(getattr(self.features, name) is not None for name in SERVER_FEATURES)
        # Two readings per feature, then two or (if the brackets differ) four reads' durations.
        expected = range(4 * measured, 4 * measured + 1) if measured < 2 else range(6, 9)
        if len(self.model_server_sample_ids) not in expected:
            raise ValueError("Each model server feature needs its two readings and their reads")
        for name in SERVER_FEATURES:
            value = getattr(self.features, name)
            if value is not None and value > 1 + STALL_FRACTION_TOLERANCE:
                raise ValueError(f"{name} exceeds 1 + {STALL_FRACTION_TOLERANCE}")
        if measured and (self.step_type != "model_call" or self.window.started_tick_ns is None):
            raise ValueError("Only an executed model call has a model server bracket")
        return self


class ModelServerIndex:
    """A run's model server readings by (resource, service, clock, metric), sorted by tick."""

    def __init__(self, samples: list[ResourceSampleFields]):
        streams: dict[tuple[str, str, str, str], list[ResourceSampleFields]] = defaultdict(list)
        # Each read's duration, by (resource, service, clock, tick).
        self.reads: dict[tuple[str, str, str, int], ResourceSampleFields] = {}
        for sample in samples:
            if sample.metric in SERVER_METRICS:
                key = (sample.resource_id, sample.service_id, sample.clock_id, sample.metric)
                streams[key].append(sample)
            elif sample.metric == SERVER_READ_SECONDS_METRIC:
                target = (sample.resource_id, sample.service_id, sample.clock_id)
                self.reads[(*target, sample.tick_ns)] = sample
        # distinct_samples allows one reading per target, metric and tick: ticks are unique.
        self.streams = {key: sorted(s, key=lambda r: r.tick_ns) for key, s in streams.items()}
        self.ticks = {key: [s.tick_ns for s in stream] for key, stream in self.streams.items()}
        self.latest_tick: dict[Target, int] = {}
        for (resource_id, service_id, clock_id, _metric), ticks in self.ticks.items():
            target = (resource_id, service_id, clock_id)
            self.latest_tick[target] = max(self.latest_tick.get(target, ticks[-1]), ticks[-1])

    @staticmethod
    def target(step: StepEventFields) -> Target | None:
        if step.step_type != "model_call" or step.resource_id is None or step.service_id is None:
            return None
        return (step.resource_id, step.service_id, step.clock_id)

    def bracket(self, step: StepEventFields, metric: str) -> CounterBracket | None:
        """This model call's own start and end readings of `metric`, or None (see module)."""
        target = self.target(step)
        started, finished = step.started_tick_ns, step.finished_tick_ns
        if target is None or started is None or finished is None:
            return None
        key = (*target, metric)
        if key not in self.streams:
            return None
        bracket = bracket_stream(self.ticks[key], self.streams[key], started, finished)
        if bracket is None:
            return None
        if (
            bracket.start.tick_ns < step.submitted_tick_ns
            or started - bracket.start.tick_ns > MAX_EDGE_GAP_NS
            or bracket.end.tick_ns - finished > MAX_EDGE_GAP_NS
        ):
            return None
        reads = self.read_durations(target, bracket)
        if reads is None:
            return None
        read_ns = sum(read.value for read in reads) * NANOSECONDS_PER_SECOND
        if read_ns > MAX_READ_SHARE_OF_SPAN * bracket.window_ns:
            return None
        if bracket.rate() > 1 + STALL_FRACTION_TOLERANCE:
            return None
        return bracket

    def read_durations(
        self, target: Target, bracket: CounterBracket
    ) -> tuple[ResourceSampleFields, ResourceSampleFields] | None:
        """The measured durations of the bracket's two reads, or None if either is not."""
        reads = tuple(
            self.reads.get((*target, reading.tick_ns)) for reading in (bracket.start, bracket.end)
        )
        if any(read is None or read.availability != "measured" for read in reads):
            return None
        return reads

    def awaits_closing_reading(self, step: StepEventFields) -> bool:
        """Whether a model call whose target has readings has none at or after its finish yet.

        A run without model server readings never waits; a call ended by cancellation never
        gets an end reading, so a live scorer waits for it until the run closes.
        """
        target = self.target(step)
        if target is None or step.started_tick_ns is None or step.finished_tick_ns is None:
            return False
        latest = self.latest_tick.get(target)
        return latest is not None and latest < step.finished_tick_ns


def extend_row(row: FeatureRowV2, step: StepEventFields, index: ModelServerIndex) -> FeatureRowV3:
    """The v3 row of a v2 row: its envelope and features unchanged, plus the server features.

    `step` is the step's latest applied event (its identity, submission, start and finish).
    """
    brackets = {metric: index.bracket(step, metric) for metric in SERVER_METRICS}
    rates = {
        name: None if bracket is None else bracket.rate()
        for name, bracket in zip(SERVER_FEATURES, brackets.values(), strict=True)
    }
    server_sample_ids = [
        reading.sample_id
        for bracket in brackets.values()
        if bracket is not None
        for reading in (bracket.start, bracket.end)
    ]
    # The reads' durations, after the readings; both metrics are normally read together, so
    # their brackets share the same two reads, listed once.
    for bracket in brackets.values():
        if bracket is not None:
            for read in index.read_durations(index.target(step), bracket):
                if read.sample_id not in server_sample_ids:
                    server_sample_ids.append(read.sample_id)
    envelope = {name: getattr(row, name) for name in FeatureRowV2.model_fields}
    return FeatureRowV3(
        **envelope
        | {
            "feature_version": FEATURE_VERSION_V3,
            "features": StepFeaturesV3(**row.features.model_dump(), **rates),
            "model_server_sample_ids": server_sample_ids,
        }
    )


@dataclass(frozen=True)
class FeatureRowsV3:
    """As `FeatureRowsV2`, with step-features-v3 rows.

    `open_bracket_step_ids` adds to v2's the model calls whose end reading has not arrived.
    """

    rows: list[FeatureRowV3]
    incomplete_step_ids: list[str]
    invalid_step_ids: list[str] = field(default_factory=list)
    open_bracket_step_ids: list[str] = field(default_factory=list)


def _latest_events(events: list[StepEventFields]) -> dict[str, StepEventFields]:
    ordered = sorted(events, key=lambda event: (event.step_id, event.sequence))
    return {
        step_id: list(history)[-1]
        for step_id, history in groupby(ordered, key=lambda event: event.step_id)
    }


def compute_feature_row_v3(
    events: Iterable[StepEventFields],
    samples: Iterable[ResourceSampleFields],
    declared_interval_seconds: float | None,
) -> FeatureRowV3:
    """One step's `step-features-v3` row; arguments and errors as `compute_feature_row`."""
    events, samples = list(events), list(samples)
    row = compute_feature_row_v2(events, samples, declared_interval_seconds)
    step = max(events, key=lambda event: event.sequence)
    return extend_row(row, step, ModelServerIndex(distinct_samples(samples, row.run_id)))


def compute_feature_rows_v3(
    events: Iterable[StepEventFields],
    samples: Iterable[ResourceSampleFields],
    declared_interval_seconds: float | None,
    *,
    isolate_invalid_steps: bool = False,
) -> FeatureRowsV3:
    """Rows for every terminal step of one run; arguments and errors as `compute_feature_rows`.

    The v2 rows are computed first, so every v2 feature, lineage and status is exactly v2's. A
    row whose model server features fail validation raises `ValueError`, or with
    `isolate_invalid_steps` is listed in `invalid_step_ids`.
    """
    events, samples = list(events), list(samples)
    base = compute_feature_rows_v2(
        events, samples, declared_interval_seconds, isolate_invalid_steps=isolate_invalid_steps
    )
    if not base.rows:
        return FeatureRowsV3([], base.incomplete_step_ids, base.invalid_step_ids)
    index = ModelServerIndex(distinct_samples(samples, base.rows[0].run_id))
    latest = _latest_events(events)
    waiting = set(base.open_bracket_step_ids)
    rows, invalid, open_brackets = [], list(base.invalid_step_ids), []
    for row in base.rows:
        step = latest[row.step_id]
        try:
            rows.append(extend_row(row, step, index))
        except ValueError:
            if not isolate_invalid_steps:
                raise
            invalid.append(row.step_id)
            continue
        if row.step_id in waiting or index.awaits_closing_reading(step):
            open_brackets.append(row.step_id)
    return FeatureRowsV3(rows, base.incomplete_step_ids, sorted(invalid), open_brackets)
