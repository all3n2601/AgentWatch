"""Synthetic test-only fixtures for step-features-v2 counter brackets; not recorded-run evidence.

Ticks are nanoseconds and counters microseconds, as the agent records them: a host PSI gain of
500,000 us over a 2 s bracket is a stall fraction of 0.25.
"""

import json
from pathlib import Path
from uuid import UUID, uuid5

import pytest
from agentwatch_features import (
    FEATURE_NAMES,
    FEATURE_NAMES_V2,
    FEATURE_VERSION_V2,
    FeatureRow,
    FeatureRowV2,
    IncompleteStepError,
    compute_feature_row_v2,
    compute_feature_rows,
    compute_feature_rows_v2,
)
from agentwatch_features.live_v2 import CLOSING_READING_WAIT_INTERVALS, COUNTER_METRICS
from agentwatch_sdk.live import ResourceSample, StepEvent
from pydantic import ValidationError

RUN = UUID("00000000-0000-4000-8000-000000000002")
IDS = UUID("5f0c3d1e-2b4a-4c6d-8e9f-0a1b2c3d4e5f")  # uuid5 namespace: deterministic record IDs
SECOND_NS = 1_000_000_000
QUARTER_NS = SECOND_NS // 4
START_NS, FINISH_NS = 1 * SECOND_NS, 3 * SECOND_NS
HOST, GROUP, USAGE = COUNTER_METRICS
V1_PSI = "cpu.psi.some.avg10.v1"
TOOL_HOST = ("tool-host-1", "agentwatch-agent-runner")
TARGETS = {
    "tool": ("tool-host-1", "agentwatch-agent-runner"),
    "model_call": ("model-server-1", "ollama"),
    "retrieval": ("docs-index-1", "retrieval-index"),
    "other": (None, None),
}
GOLDEN_V1 = Path(__file__).parent / "fixtures" / "step-features-v1-golden.json"


def event(step_id, sequence, state, *, step_type="tool", clock="clock-1", **ticks):
    resource, service = TARGETS[step_type]
    started = ticks.get("started", START_NS) if sequence and state != "cancelled" else None
    terminal = state in {"completed", "failed", "cancelled"}
    payload = {
        "contract_version": "live-contracts-v1",
        "record_type": "step_event",
        "run_id": str(RUN),
        "task_id": "fixture-task-v2",
        "event_id": str(uuid5(IDS, f"{step_id}/{clock}/{sequence}")),
        "step_id": step_id,
        "step_type": step_type,
        "parent_step_id": None,
        "trace_id": "a" * 32,
        "span_id": "b" * 16,
        "resource_id": resource,
        "service_id": service,
        "sequence": sequence,
        "state": state,
        "observed_at": "2026-12-04T00:00:00Z",
        "clock_id": clock,
        "submitted_tick_ns": ticks.get("submitted", 0),
        "started_tick_ns": started,
        "finished_tick_ns": ticks.get("finished", FINISH_NS) if terminal else None,
        "cpu_seconds": None,
        "cpu_scope": None,
        "reason": "Fixture stop" if state in {"failed", "cancelled"} else None,
    }
    return StepEvent.model_validate(payload)


def completed(step_id="tool-1", **options):
    return [event(step_id, n, state, **options) for n, state in enumerate(STATES)]


STATES = ("queued", "running", "completed")


def counter(tick_ns, value, metric=HOST, availability="measured", *, target=TOOL_HOST, **changes):
    payload = {
        "contract_version": "live-contracts-v1",
        "record_type": "resource_sample",
        "run_id": str(RUN),
        "task_id": "fixture-task-v2",
        "sample_id": str(uuid5(IDS, f"{target}/{changes}/{metric}/{tick_ns}")),
        "resource_id": target[0],
        "service_id": target[1],
        "resource_class": "cpu_sandbox",
        "observed_at": "2026-12-04T00:00:01Z",
        "clock_id": "clock-1",
        "tick_ns": tick_ns,
        "metric": metric,
        "unit": "percent" if metric == V1_PSI else "microseconds",
        "value": float(value) if availability == "measured" else None,
        "availability": availability,
        "reason": None if availability == "measured" else "Fixture reading not available",
    }
    return ResourceSample.model_validate(payload | changes)


def series(metric, values, start_ns=START_NS - QUARTER_NS, every_ns=QUARTER_NS, **options):
    return [counter(start_ns + i * every_ns, v, metric, **options) for i, v in enumerate(values)]


def row_for(samples, events=None, interval=0.25) -> FeatureRowV2:
    return compute_feature_row_v2(events or completed(), samples, interval)


def test_v2_appends_four_features_to_the_v1_allowlist_in_order():
    assert FEATURE_NAMES_V2[: len(FEATURE_NAMES)] == FEATURE_NAMES
    assert FEATURE_NAMES_V2[len(FEATURE_NAMES) :] == (
        "cpu_psi_stall_fraction",
        "cgroup_psi_stall_fraction",
        "cgroup_cpu_usage_rate",
        "cpu_window_seconds",
    )
    assert FEATURE_VERSION_V2 == "step-features-v2"


def test_readings_exactly_at_start_and_finish_are_the_bracket():
    samples = [
        counter(START_NS - QUARTER_NS, 0.0),
        counter(START_NS, 1_000_000.0),
        counter(FINISH_NS, 1_500_000.0),
        counter(FINISH_NS + QUARTER_NS, 9_000_000.0),
    ]
    row = row_for(samples)
    assert row.feature_version == "step-features-v2"
    assert row.features.cpu_psi_stall_fraction == 0.25  # 500,000 us / 2,000,000 us
    assert row.features.cpu_window_seconds == 2.0
    assert row.counter_sample_ids == [samples[1].sample_id, samples[2].sample_id]
    # v1 reads no counter metric, so for v1 the step's target has no sampler at all.
    assert row.telemetry.status == "empty" and row.source_sample_ids == []


def test_a_bracket_is_the_latest_reading_before_and_the_earliest_after():
    # Readings every 0.25 s from 0.75 s; the step runs 1.1 s to 1.2 s, between two samples.
    events = completed(started=1_100_000_000, finished=1_200_000_000)
    samples = series(HOST, (100.0, 200.0, 450.0, 700.0))
    row = row_for(samples, events)
    assert row.counter_sample_ids == [samples[1].sample_id, samples[2].sample_id]
    assert row.features.cpu_window_seconds == 0.25
    assert row.features.cpu_psi_stall_fraction == pytest.approx(250.0 / 250_000.0)


def test_each_counter_gives_its_own_feature():
    samples = (
        series(HOST, (0.0, 1_000_000.0, 2_000_000.0, 3_000_000.0, 4_000_000.0, 4_000_000.0))
        + series(GROUP, (0.0, 0.0, 0.0, 0.0, 0.0, 0.0))
        + series(USAGE, (0.0, 500_000.0, 1_000_000.0, 1_500_000.0, 2_000_000.0, 9_000_000.0))
    )
    events = completed(started=START_NS, finished=START_NS + 3 * QUARTER_NS)
    row = row_for(samples, events)
    # Brackets: 1.0 s (index 1) to 1.75 s (index 4), 0.75 s.
    assert row.features.cpu_psi_stall_fraction == pytest.approx(4.0)  # kept, never clipped
    assert row.features.cgroup_psi_stall_fraction == 0.0  # a measured zero stays zero
    assert row.features.cgroup_cpu_usage_rate == pytest.approx(2.0)  # two cores busy
    assert row.features.cpu_window_seconds == 0.75
    assert len(row.counter_sample_ids) == 6
    assert row.counter_sample_ids[:2] == [samples[1].sample_id, samples[4].sample_id]


@pytest.mark.parametrize(
    "ticks",
    [
        (START_NS + 1, FINISH_NS + QUARTER_NS),  # nothing at or before the start
        (START_NS - QUARTER_NS, FINISH_NS - 1),  # nothing at or after the finish
        (FINISH_NS + 1, FINISH_NS + 2),
        (),
    ],
    ids=["no-reading-before", "no-reading-after", "all-after", "no-readings"],
)
def test_a_missing_bracketing_reading_is_null_not_zero(ticks):
    row = row_for([counter(tick, 100.0 * n) for n, tick in enumerate(ticks)])
    assert row.features.cpu_psi_stall_fraction is None
    assert row.features.cpu_window_seconds is None
    assert row.counter_sample_ids == []


@pytest.mark.parametrize(
    "values",
    [(100.0, 50.0), (100.0, 300.0, 200.0, 400.0), (100.0, 100.0, 99.0)],
    ids=["reset-at-end", "reset-and-recovery-inside", "reset-at-end-after-flat"],
)
def test_a_counter_decrease_in_the_bracket_is_a_reset_not_negative_load(values):
    every_ns = (FINISH_NS - START_NS) // (len(values) - 1)
    row = row_for(series(HOST, values, start_ns=START_NS, every_ns=every_ns))
    assert row.features.cpu_psi_stall_fraction is None


def test_a_decrease_outside_the_bracket_does_not_matter():
    samples = [
        counter(START_NS - QUARTER_NS, 900.0),
        counter(START_NS, 100.0),
        counter(FINISH_NS, 300.0),
        counter(FINISH_NS + QUARTER_NS, 1.0),
    ]
    assert row_for(samples).features.cpu_psi_stall_fraction == pytest.approx(200.0 / 2_000_000.0)


@pytest.mark.parametrize("availability", ["missing", "unsupported", "malformed", "unavailable"])
@pytest.mark.parametrize("position", ["start", "inside", "end"])
def test_any_unmeasured_reading_in_the_bracket_voids_it(availability, position):
    tick = {"start": START_NS, "inside": START_NS + QUARTER_NS, "end": FINISH_NS}[position]
    samples = [counter(START_NS, 0.0), counter(FINISH_NS, 400.0)]
    samples = [s for s in samples if s.tick_ns != tick] + [counter(tick, None, HOST, availability)]
    assert row_for(samples).features.cpu_psi_stall_fraction is None


def test_an_unmeasured_latest_reading_is_not_skipped_for_an_earlier_measured_one():
    samples = [
        counter(START_NS - 2 * QUARTER_NS, 0.0),
        counter(START_NS - QUARTER_NS, None, HOST, "unavailable"),
        counter(FINISH_NS, 400.0),
    ]
    assert row_for(samples).features.cpu_psi_stall_fraction is None


def test_unmeasured_readings_outside_the_bracket_do_not_matter():
    samples = [
        counter(START_NS - QUARTER_NS, None, HOST, "unsupported"),
        counter(START_NS, 0.0),
        counter(FINISH_NS, 400.0),
        counter(FINISH_NS + QUARTER_NS, None, HOST, "malformed"),
    ]
    assert row_for(samples).features.cpu_psi_stall_fraction == pytest.approx(0.0002)


def test_a_zero_length_bracket_is_null():
    events = completed(submitted=START_NS, started=START_NS, finished=START_NS)
    assert row_for([counter(START_NS, 10.0)], events).features.cpu_window_seconds is None
    # The same zero-duration step between two readings has a bracket.
    around = [counter(START_NS - 1, 10.0), counter(START_NS + 1, 12.0)]
    row = row_for(around, events)
    assert row.features.cpu_window_seconds == 2e-9
    assert row.features.cpu_psi_stall_fraction == pytest.approx(1000.0)


def test_consecutive_steps_share_their_boundary_reading():
    samples = series(HOST, (0.0, 100.0, 300.0), start_ns=START_NS, every_ns=SECOND_NS)
    events = completed("a-first", finished=2 * SECOND_NS) + completed(
        "b-second", started=2 * SECOND_NS, finished=FINISH_NS
    )
    first, second = compute_feature_rows_v2(events, samples, 0.25).rows
    assert first.counter_sample_ids[1] == second.counter_sample_ids[0] == samples[1].sample_id
    assert first.features.cpu_window_seconds + second.features.cpu_window_seconds == 2.0


@pytest.mark.parametrize("step_type", ["model_call", "retrieval", "other"])
def test_steps_on_other_resources_read_the_tool_hosts_counters(step_type):
    samples = [counter(START_NS, 0.0, metric) for metric in COUNTER_METRICS] + [
        counter(FINISH_NS, 200_000.0, metric) for metric in COUNTER_METRICS
    ]
    row = row_for(samples, completed("step-1", step_type=step_type))
    assert row.telemetry.status in {"empty", "missing"}  # v1 joins by resource and finds none
    assert row.source_sample_ids == []
    assert row.features.cpu_psi_stall_fraction == pytest.approx(0.1)
    assert row.features.cgroup_psi_stall_fraction == pytest.approx(0.1)
    assert row.features.cgroup_cpu_usage_rate == pytest.approx(0.1)


def test_each_step_reads_only_its_own_clock_domain():
    on_two = [
        counter(START_NS, 0.0, clock_id="clock-2"),
        counter(FINISH_NS, 2000.0, clock_id="clock-2"),
    ]
    on_one = [counter(START_NS, 0.0), counter(FINISH_NS, 1000.0)]
    events = completed("a-clock-1") + completed("b-clock-2", clock="clock-2")
    first, second = compute_feature_rows_v2(events, on_one + on_two, 0.25).rows
    assert first.features.cpu_psi_stall_fraction == pytest.approx(0.0005)
    assert second.features.cpu_psi_stall_fraction == pytest.approx(0.001)
    assert set(first.counter_sample_ids) == {s.sample_id for s in on_one}
    assert set(second.counter_sample_ids) == {s.sample_id for s in on_two}
    # A clock with no counter readings gives no value, never another clock's.
    only = compute_feature_rows_v2(completed("c", clock="clock-3"), on_one, 0.25).rows[0]
    assert only.features.cpu_psi_stall_fraction is None


def test_a_metric_from_two_sources_in_one_clock_is_ambiguous():
    other = ("tool-host-2", "agentwatch-agent-runner")
    samples = [counter(START_NS, 0.0), counter(FINISH_NS, 1000.0)] + [
        counter(START_NS, 0.0, target=other),
        counter(FINISH_NS, 5000.0, target=other),
        counter(START_NS, 0.0, USAGE),
        counter(FINISH_NS, 1000.0, USAGE),
    ]
    row = row_for(samples)
    assert row.features.cpu_psi_stall_fraction is None
    assert row.features.cgroup_cpu_usage_rate == pytest.approx(0.0005)  # one source: kept


def test_a_step_that_never_started_has_no_bracket():
    events = [event("tool-1", 0, "queued"), event("tool-1", 1, "cancelled")]
    row = row_for([counter(0, 0.0), counter(FINISH_NS, 100.0)], events)
    assert all(getattr(row.features, name) is None for name in FEATURE_NAMES_V2[-4:])
    assert row.counter_sample_ids == []


def test_v1_features_and_envelope_are_exactly_the_v1_row():
    samples = (
        series(V1_PSI, (10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0, 90.0, 95.0))
        + series(HOST, (0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0))
        + series("cpu.cgroup.throttled_usec.v1", tuple(range(10)))
    )
    events = completed("tool-1") + completed("model-1", step_type="model_call")
    v1 = compute_feature_rows(events, samples, 0.25).rows
    v2 = compute_feature_rows_v2(events, samples, 0.25).rows
    assert [row.step_id for row in v2] == [row.step_id for row in v1]
    for old, new in zip(v1, v2, strict=True):
        dumped = new.model_dump(mode="json")
        assert dumped.pop("counter_sample_ids") is not None
        assert dumped.pop("feature_version") == "step-features-v2"
        features = dumped.pop("features")
        expected = old.model_dump(mode="json")
        expected_features = expected.pop("features")
        del expected["feature_version"]
        assert dumped == expected
        assert {name: features[name] for name in FEATURE_NAMES} == expected_features


def test_v1_rows_match_the_frozen_golden_output():
    """step-features-v1 values are immutable: this output was written before v2 existed."""
    golden = json.loads(GOLDEN_V1.read_text(encoding="utf-8"))
    rows = compute_feature_rows(golden_events(), golden_samples(), 0.25).rows
    assert [row.model_dump(mode="json") for row in rows] == golden


def golden_events():
    return (
        completed("tool-1")
        + completed("tool-short", started=1_100_000_000, finished=1_200_000_000)
        + completed("model-1", step_type="model_call")
        + [event("cancelled-1", 0, "queued"), event("cancelled-1", 1, "cancelled")]
    )


def golden_samples():
    return (
        series(V1_PSI, (10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0, 90.0, 95.0))
        + series(
            "cpu.cgroup.throttled_usec.v1", (0.0, 5.0, 5.0, 9.0, 12.0, 12.0, 20.0, 1.0, 2.0, 3.0)
        )
        + series(HOST, tuple(1000.0 * n for n in range(10)))
        + series(USAGE, tuple(500.0 * n for n in range(10)))
    )


def test_incomplete_and_invalid_steps_are_reported_as_in_v1():
    running = [event("running-1", 0, "queued"), event("running-1", 1, "running")]
    bad = [event("bad-1", 0, "queued"), event("bad-1", 2, "completed")]  # skips running
    result = compute_feature_rows_v2(
        completed() + running + bad, [], 0.25, isolate_invalid_steps=True
    )
    assert [row.step_id for row in result.rows] == ["tool-1"]
    assert result.incomplete_step_ids == ["running-1"]
    assert result.invalid_step_ids == ["bad-1"]
    with pytest.raises(ValueError):
        compute_feature_rows_v2(completed() + bad, [], 0.25)
    with pytest.raises(IncompleteStepError):
        compute_feature_row_v2(running, [], 0.25)
    assert compute_feature_rows_v2([], [], 0.25).rows == []


def test_v2_row_round_trips_and_rejects_inconsistent_counters():
    row = row_for([counter(START_NS, 0.0), counter(FINISH_NS, 100.0)])
    payload = row.model_dump(mode="json")
    assert FeatureRowV2.model_validate(payload) == row
    assert isinstance(row, FeatureRow)  # the v1 envelope rules apply to v2 rows too
    with pytest.raises(ValidationError):
        FeatureRow.model_validate(payload)  # a v1 row cannot carry v2 features
    broken = [
        {"features": payload["features"] | {"cpu_window_seconds": None}},
        {"features": payload["features"] | {"cgroup_cpu_usage_rate": -0.1}},
        {"features": payload["features"] | {"cgroup_cpu_usage_rate": float("inf")}},
        {"features": payload["features"] | {"cpu_window_seconds": 0.0}},
        {"counter_sample_ids": []},
        {"counter_sample_ids": payload["counter_sample_ids"] * 2},
        {"feature_version": "step-features-v1"},
    ]
    for change in broken:
        with pytest.raises(ValidationError):
            FeatureRowV2.model_validate(payload | change)


def test_steps_whose_bracket_can_still_close_are_listed():
    events = completed("a-done", finished=2 * SECOND_NS) + completed(
        "b-open", started=2 * SECOND_NS, finished=FINISH_NS
    )
    samples = [
        counter(START_NS, 0.0),
        counter(2 * SECOND_NS, 10.0),
        counter(2 * SECOND_NS, 5.0, USAGE),
    ]
    result = compute_feature_rows_v2(events, samples, 0.25)
    assert result.open_bracket_step_ids == ["b-open"]
    # A reading exactly at the finish closes the bracket; an unmeasured one closes it too.
    closing = counter(FINISH_NS, None, HOST, "unavailable")
    assert compute_feature_rows_v2(events, samples + [closing], 0.25).open_bracket_step_ids == [
        "b-open"  # cpu.cgroup.usage_usec.v1 still has no reading at or after 3 s
    ]
    closed = samples + [closing, counter(FINISH_NS, 9.0, USAGE)]
    assert compute_feature_rows_v2(events, closed, 0.25).open_bracket_step_ids == []


def test_a_counter_that_stops_is_waited_for_only_three_intervals_past_the_finish():
    """A sampler that stops one counter must not hold the step, and every later one, until the
    run closes: once another reading on the clock is three declared intervals (0.75 s) past the
    finish (3 s), the step is scored with that counter's features null."""
    started = [counter(START_NS, 0.0)]  # the PSI total stops after the step starts
    other = series(V1_PSI, (1.0, 2.0, 3.0), start_ns=FINISH_NS + QUARTER_NS)  # 3.25-3.75 s

    def waiting(samples):
        return compute_feature_rows_v2(completed(), samples, 0.25).open_bracket_step_ids

    assert waiting(started + other[:2]) == ["tool-1"]  # the clock has reached 3.5 s
    assert CLOSING_READING_WAIT_INTERVALS == 3
    result = compute_feature_rows_v2(completed(), started + other, 0.25)  # reached 3.75 s
    assert result.open_bracket_step_ids == []
    assert result.rows[0].features.cpu_psi_stall_fraction is None
    assert result.rows[0].counter_sample_ids == []


def test_an_ambiguous_counter_stream_is_never_waited_for():
    """A stream with two sources on one clock never gives a bracket, so no reading can close
    one: waiting on it would only delay the step."""
    other = ("tool-host-2", "agentwatch-agent-runner")
    samples = [counter(START_NS, 0.0), counter(START_NS, 0.0, target=other)]
    assert compute_feature_rows_v2(completed(), samples, 0.25).open_bracket_step_ids == []


def test_without_a_declared_interval_a_step_waits_until_the_run_closes():
    """Nothing bounds the wait in sampling intervals, so the step waits for its closing reading
    however far the source's other readings go; only the run's close ends the wait."""
    samples = [counter(START_NS, 0.0)] + series(V1_PSI, (1.0,) * 8, start_ns=FINISH_NS)
    assert compute_feature_rows_v2(completed(), samples, None).open_bracket_step_ids == ["tool-1"]
    assert compute_feature_rows_v2(completed(), samples, 0.25).open_bracket_step_ids == []


def test_only_the_counters_own_source_advances_the_limit():
    """Another sampler's readings say nothing about whether this counter's source is late: a
    model server's readings well past the finish do not end the wait, so a contended tool host
    whose rounds lag is never cut off early; the tool host's own readings do end it."""
    model_server = ("model-server-1", "ollama")
    started = [counter(START_NS, 0.0)]
    elsewhere = series(V1_PSI, (1.0,) * 8, start_ns=FINISH_NS, target=model_server)

    def waiting(samples):
        return compute_feature_rows_v2(completed(), samples, 0.25).open_bracket_step_ids

    assert waiting(started + elsewhere) == ["tool-1"]  # the tool host has stopped entirely
    own = series(V1_PSI, (1.0, 2.0, 3.0, 4.0), start_ns=FINISH_NS)  # 3-3.75 s, tool host
    assert waiting(started + elsewhere + own[:3]) == ["tool-1"]
    assert waiting(started + elsewhere + own) == []


def test_a_clock_without_counters_and_an_unstarted_step_never_wait():
    v1_only = series(V1_PSI, (10.0, 20.0))
    assert compute_feature_rows_v2(completed(), v1_only, 0.25).open_bracket_step_ids == []
    other_clock = [counter(START_NS, 0.0, clock_id="clock-2")]
    assert compute_feature_rows_v2(completed(), other_clock, 0.25).open_bracket_step_ids == []
    cancelled = [event("tool-1", 0, "queued"), event("tool-1", 1, "cancelled")]
    early = [counter(0, 0.0)]
    assert compute_feature_rows_v2(cancelled, early, 0.25).open_bracket_step_ids == []


def test_an_overflowing_counter_rate_is_invalid_evidence_for_its_step_only():
    # A 1e308 us gain over 2 s has no finite rate; the row cannot be built.
    samples = [counter(START_NS, 0.0), counter(FINISH_NS, 1e308)]
    events = completed("a-overflow") + completed("b-fine", clock="clock-2")
    with pytest.raises(ValueError):
        compute_feature_rows_v2(events, samples, 0.25)
    with pytest.raises(ValueError):
        compute_feature_row_v2(completed("a-overflow"), samples, 0.25)
    result = compute_feature_rows_v2(events, samples, 0.25, isolate_invalid_steps=True)
    assert [row.step_id for row in result.rows] == ["b-fine"]
    assert result.invalid_step_ids == ["a-overflow"]
