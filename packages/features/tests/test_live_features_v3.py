"""Synthetic test-only fixtures for step-features-v3 model server brackets; not recorded evidence.

Ticks are nanoseconds and counters microseconds, as the agent records them: a model server PSI
gain of 500,000 us over a 2 s bracket is a stall fraction of 0.25. A model call is submitted at
0.5 s, starts at 1 s and finishes at 3 s; the runner reads just before 1 s and just after 3 s.
"""

import pytest
from agentwatch_features import (
    FEATURE_NAMES_V2,
    FEATURE_NAMES_V3,
    FEATURE_VERSION_V3,
    FeatureRowV2,
    FeatureRowV3,
    compute_feature_row_v3,
    compute_feature_rows_v2,
    compute_feature_rows_v3,
)
from agentwatch_features.live_v3 import MAX_EDGE_GAP_NS, SERVER_FEATURES, SERVER_METRICS
from pydantic import ValidationError
from test_live_features_v2 import (
    FINISH_NS,
    HOST,
    SECOND_NS,
    START_NS,
    TARGETS,
    completed,
    counter,
    event,
    golden_events,
    golden_samples,
)

SOME, FULL = SERVER_METRICS
SERVER = TARGETS["model_call"]
SUBMITTED_NS = SECOND_NS // 2
BEFORE_START_NS = START_NS - 1_000_000  # 1 ms before the start tick
AFTER_FINISH_NS = FINISH_NS + 1_000_000  # 1 ms after the finish tick


def reading(tick_ns, value, metric=SOME, availability="measured", **changes):
    return counter(
        tick_ns, value, metric, availability, target=SERVER, resource_class="inference", **changes
    )


def call(step_id="model-call-1", **ticks):
    return completed(step_id, step_type="model_call", submitted=SUBMITTED_NS, **ticks)


def bracket(some=(1_000_000.0, 1_500_000.0), full=(400_000.0, 600_000.0)):
    """The two edge readings of one call, both metrics, as agent-runner-v6 takes them."""
    return [
        reading(BEFORE_START_NS, some[0]),
        reading(BEFORE_START_NS, full[0], FULL),
        reading(AFTER_FINISH_NS, some[1]),
        reading(AFTER_FINISH_NS, full[1], FULL),
    ]


def row_for(samples, events=None) -> FeatureRowV3:
    return compute_feature_row_v3(events or call(), samples, 0.25)


def server_values(row):
    return tuple(getattr(row.features, name) for name in SERVER_FEATURES)


def test_v3_appends_two_model_server_features_to_v2_in_order():
    assert FEATURE_NAMES_V3[: len(FEATURE_NAMES_V2)] == FEATURE_NAMES_V2
    assert FEATURE_NAMES_V3[len(FEATURE_NAMES_V2) :] == (
        "model_server_psi_stall_fraction",
        "model_server_psi_full_stall_fraction",
    )
    assert FEATURE_VERSION_V3 == "step-features-v3"


def test_a_model_call_is_bracketed_by_its_own_edge_readings():
    samples = bracket()
    row = row_for(samples)
    span_us = (AFTER_FINISH_NS - BEFORE_START_NS) / 1_000
    assert row.feature_version == "step-features-v3"
    assert server_values(row) == (500_000 / span_us, 200_000 / span_us)
    # Per metric in SERVER_METRICS order: its start, then its end reading.
    assert row.model_server_sample_ids == [samples[i].sample_id for i in (0, 2, 1, 3)]
    # The readings are neither v1 window samples nor v2 counters.
    assert row.source_sample_ids == [] and row.counter_sample_ids == []


def test_journals_without_model_server_readings_still_get_rows_with_missing_values():
    # Every journal before agent-runner-v6: v2 counters only.
    samples = [counter(START_NS, 0.0), counter(FINISH_NS, 1_000_000.0)]
    events = completed("tool-1") + call()
    rows = compute_feature_rows_v3(events, samples, 0.25).rows
    assert [row.step_id for row in rows] == ["model-call-1", "tool-1"]
    for row in rows:
        assert server_values(row) == (None, None)  # missing, never 0
        assert row.model_server_sample_ids == []
        assert row.features.cpu_psi_stall_fraction == 0.5  # the v2 inputs are still there


def test_v2_values_and_envelope_are_exactly_the_v2_row():
    events = golden_events() + call("model-call-2")
    samples = golden_samples() + bracket()
    v2 = compute_feature_rows_v2(events, samples, 0.25).rows
    v3 = compute_feature_rows_v3(events, samples, 0.25).rows
    assert [row.step_id for row in v3] == [row.step_id for row in v2]
    for old, new in zip(v2, v3, strict=True):
        dumped = new.model_dump(mode="json")
        dumped.pop("model_server_sample_ids")
        assert dumped.pop("feature_version") == "step-features-v3"
        features = dumped.pop("features")
        expected = old.model_dump(mode="json")
        expected_features = expected.pop("features")
        del expected["feature_version"]
        assert dumped == expected
        assert {name: features[name] for name in FEATURE_NAMES_V2} == expected_features


def test_model_server_readings_never_change_a_v2_row():
    events = golden_events() + call("model-call-2")
    without = compute_feature_rows_v2(events, golden_samples(), 0.25)
    with_readings = compute_feature_rows_v2(events, golden_samples() + bracket(), 0.25)
    assert [r.model_dump(mode="json") for r in with_readings.rows] == [
        r.model_dump(mode="json") for r in without.rows
    ]
    assert with_readings.open_bracket_step_ids == without.open_bracket_step_ids


@pytest.mark.parametrize("step_type", ["tool", "retrieval", "other"])
def test_only_model_calls_have_model_server_features(step_type):
    # Even readings on the step's own target are not a model call's bracket.
    target = TARGETS[step_type]
    samples = bracket()
    if None not in target:
        samples += [
            counter(START_NS - 1, 0.0, SOME, target=target, resource_class="inference"),
            counter(FINISH_NS + 1, 10.0, SOME, target=target, resource_class="inference"),
        ]
    row = row_for(samples, completed("step-1", step_type=step_type))
    assert server_values(row) == (None, None)
    assert row.model_server_sample_ids == []


@pytest.mark.parametrize(
    "ticks",
    [
        # The start reading was taken before this call was submitted: another call's reading.
        (SUBMITTED_NS - 1, AFTER_FINISH_NS),
        # No reading at or before the start, or at or after the finish.
        (START_NS + 1, AFTER_FINISH_NS),
        (BEFORE_START_NS, FINISH_NS - 1),
        # The end reading is more than MAX_EDGE_GAP_NS after the finish: not this call's.
        (BEFORE_START_NS, FINISH_NS + MAX_EDGE_GAP_NS + 1),
    ],
)
def test_readings_not_taken_at_this_calls_edges_give_null(ticks):
    start, end = ticks
    row = row_for([reading(start, 0.0), reading(end, 100.0)])
    assert row.features.model_server_psi_stall_fraction is None
    assert row.model_server_sample_ids == []


def test_a_start_reading_too_long_before_the_start_gives_null():
    # Submitted at 0 and started 1.5 s later (a long admission wait): the reading at 0.2 s
    # is after submission but more than 1 s before the start.
    events = completed("model-call-1", step_type="model_call", submitted=0, started=1_500_000_000)
    samples = [reading(200_000_000, 0.0), reading(AFTER_FINISH_NS, 100.0)]
    assert row_for(samples, events).features.model_server_psi_stall_fraction is None
    edge = [reading(500_000_000, 0.0), reading(AFTER_FINISH_NS, 100.0)]  # exactly 1 s before
    assert row_for(edge, events).features.model_server_psi_stall_fraction is not None


@pytest.mark.parametrize("position", [0, 2])
@pytest.mark.parametrize("availability", ["unavailable", "unsupported", "malformed"])
def test_an_unmeasured_edge_reading_gives_null_not_zero(availability, position):
    samples = bracket()
    samples[position] = reading(samples[position].tick_ns, None, SOME, availability)
    row = row_for(samples)
    assert row.features.model_server_psi_stall_fraction is None
    # The other metric's own readings are unaffected.
    assert row.features.model_server_psi_full_stall_fraction is not None
    assert row.model_server_sample_ids == [samples[1].sample_id, samples[3].sample_id]


def test_a_kernel_without_full_lines_leaves_only_full_missing():
    samples = bracket()
    samples[1] = reading(BEFORE_START_NS, None, FULL, "unsupported")
    samples[3] = reading(AFTER_FINISH_NS, None, FULL, "unsupported")
    some, full = server_values(row_for(samples))
    assert some is not None and full is None


def test_a_counter_reset_between_the_edges_gives_null():
    # The cgroup was recreated with a fresh counter: the end total is below the start total.
    row = row_for(bracket(some=(1_000_000.0, 10.0)))
    assert row.features.model_server_psi_stall_fraction is None
    assert row.features.model_server_psi_full_stall_fraction is not None


def test_a_measured_zero_gain_is_zero_not_missing():
    row = row_for(bracket(some=(7.0, 7.0), full=(3.0, 3.0)))
    assert server_values(row) == (0.0, 0.0)


def test_readings_in_another_clock_or_of_another_server_are_not_used():
    other_clock = [s.model_copy(update={"clock_id": "clock-2"}) for s in bracket()]
    assert server_values(row_for(other_clock)) == (None, None)
    other_server = [
        reading(BEFORE_START_NS, 0.0, resource_id="model-server-2"),
        reading(AFTER_FINISH_NS, 100.0, resource_id="model-server-2"),
    ]
    assert server_values(row_for(other_server)) == (None, None)


def test_a_model_call_that_never_started_has_no_bracket():
    events = [
        event("model-call-1", 0, "queued", step_type="model_call"),
        event("model-call-1", 1, "cancelled", step_type="model_call"),
    ]
    row = row_for(bracket(), events)
    assert server_values(row) == (None, None)


def test_consecutive_calls_each_use_only_their_own_readings():
    first = call("model-call-1", started=START_NS, finished=FINISH_NS)
    second_start, second_finish = 5 * SECOND_NS, 6 * SECOND_NS
    second = completed(
        "model-call-2",
        step_type="model_call",
        submitted=4 * SECOND_NS,
        started=second_start,
        finished=second_finish,
    )
    samples = [
        reading(BEFORE_START_NS, 0.0),
        reading(AFTER_FINISH_NS, 1_000.0),
        reading(second_start - 1_000, 1_000.0),
        reading(second_finish + 1_000, 1_000_000.0),
    ]
    rows = {r.step_id: r for r in compute_feature_rows_v3(first + second, samples, 0.25).rows}
    assert rows["model-call-1"].model_server_sample_ids == [s.sample_id for s in samples[:2]]
    assert rows["model-call-2"].model_server_sample_ids == [s.sample_id for s in samples[2:]]
    # A missing end reading of the second call never borrows a later reading.
    lost_end = compute_feature_rows_v3(first + second, samples[:3], 0.25).rows
    assert {r.step_id: server_values(r)[0] is None for r in lost_end} == {
        "model-call-1": False,
        "model-call-2": True,
    }


def test_model_calls_awaiting_their_end_reading_are_listed():
    events = completed("tool-1") + call()
    start_only = bracket()[:2]
    result = compute_feature_rows_v3(events, start_only, 0.25)
    assert result.open_bracket_step_ids == ["model-call-1"]
    assert compute_feature_rows_v3(events, bracket(), 0.25).open_bracket_step_ids == []
    # Without model server readings nothing waits for one; v2's waiting steps still wait.
    v2_waiting = [counter(START_NS, 0.0, HOST)]
    result = compute_feature_rows_v3(events, v2_waiting, 0.25)
    assert result.open_bracket_step_ids == ["model-call-1", "tool-1"]
    assert compute_feature_rows_v3(events, [], 0.25).open_bracket_step_ids == []


def test_v3_row_round_trips_and_rejects_inconsistent_model_server_features():
    row = row_for(bracket())
    payload = row.model_dump(mode="json")
    assert FeatureRowV3.model_validate(payload) == row
    assert isinstance(row, FeatureRowV2)
    with pytest.raises(ValidationError):
        FeatureRowV2.model_validate(payload)  # a v2 row cannot carry v3 features
    broken = [
        {"features": payload["features"] | {"model_server_psi_stall_fraction": -0.1}},
        {"features": payload["features"] | {"model_server_psi_full_stall_fraction": float("nan")}},
        {"model_server_sample_ids": []},
        {"model_server_sample_ids": payload["model_server_sample_ids"][:1] * 4},
        {"step_type": "tool"},
        {"feature_version": "step-features-v2"},
    ]
    for change in broken:
        with pytest.raises(ValidationError):
            FeatureRowV3.model_validate(payload | change)


def test_an_overflowing_model_server_rate_is_invalid_evidence_for_its_step_only():
    events = call("model-call-1") + completed("tool-1")
    samples = [reading(BEFORE_START_NS, 0.0), reading(AFTER_FINISH_NS, 1e308)]
    with pytest.raises(ValueError):
        compute_feature_rows_v3(events, samples, 0.25)
    result = compute_feature_rows_v3(events, samples, 0.25, isolate_invalid_steps=True)
    assert [row.step_id for row in result.rows] == ["tool-1"]
    assert result.invalid_step_ids == ["model-call-1"]
    assert compute_feature_rows_v3([], [], 0.25).rows == []
