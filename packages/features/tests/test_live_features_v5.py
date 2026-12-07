"""Synthetic test-only fixtures for step-features-v5; not recorded-run evidence.

Ticks are nanoseconds, as the agent records them. Unless a test says otherwise a step is
submitted at 0.5 s, starts at 1 s and finishes at 3 s (2 s of execution), and its run samples
the GPU and host PSI on the step's clock. Every value, timing and reading here is invented.
"""

import math

import pytest
from agentwatch_features import (
    FEATURE_NAMES_V3,
    FEATURE_NAMES_V5,
    FEATURE_VERSION_V5,
    IncompleteStepError,
    compute_feature_row_v5,
    compute_feature_rows_v3,
    compute_feature_rows_v5,
)
from agentwatch_features.live_v5 import (
    EMPTY_HISTORY_SHA256,
    GAP_FEATURES,
    GPU_FEATURES,
    HOST_PSI_FEATURES,
    MODEL_FEATURES,
    RETRIEVAL_FEATURES,
    RUN_RATIO_FEATURES,
    TEST_FEATURES,
    TIMING_FEATURES,
    FeatureRowV5,
    history_digest,
)
from agentwatch_sdk.live import StepEvent
from pydantic import ValidationError
from test_live_features_v2 import (
    FINISH_NS,
    QUARTER_NS,
    SECOND_NS,
    START_NS,
    V1_PSI,
    completed,
    counter,
    event,
)

SUBMITTED_NS = SECOND_NS // 2
GPU = ("gpu-1", "nvidia-nvml")
HOST_TOTAL = "cpu.psi.some.total_usec.v1"
GPU_METRICS = {
    "gpu.nvml.utilization.gpu.v1": "percent",
    "gpu.nvml.clock.sm_mhz.v1": "megahertz",
    "gpu.nvml.power.usage_watts.v1": "watts",
    "gpu.nvml.utilization.memory.v1": "percent",
}
UTILIZATION, SM_CLOCK, POWER, MEMORY = GPU_METRICS
MODEL_TIMING = {
    "prompt_tokens": 500,
    "output_tokens": 40,
    "prompt_eval_seconds": 0.25,
    "output_eval_seconds": 1.0,
    "server_load_seconds": 0.01,
    "server_total_seconds": 1.3,
    "server_unattributed_seconds": 0.04,
    "client_wall_seconds": 1.5,
    "client_outside_server_seconds": 0.2,
    "request_tick_ns": START_NS + SECOND_NS // 10,
    "time_to_first_output_seconds": 0.4,
    "time_to_last_chunk_seconds": 1.45,
}


def gpu(tick_ns, value, metric=UTILIZATION, availability="measured", *, target=GPU):
    return counter(
        tick_ns,
        value,
        metric,
        availability,
        target=target,
        resource_class="inference",
        unit=GPU_METRICS[metric],
    )


def avg10(tick_ns, value, availability="measured"):
    return counter(tick_ns, value, V1_PSI, availability)


def timed(events, **timing):
    """The step's events with its terminal event carrying `timing` (ADR 0024 fields)."""
    *earlier, terminal = events
    payload = terminal.model_dump(mode="json") | timing
    return [*earlier, StepEvent.model_validate(payload)]


def model_call(step_id="model-call-1", timing=None, **ticks):
    events = completed(step_id, step_type="model_call", **{"submitted": SUBMITTED_NS} | ticks)
    return events if timing is None else timed(events, model_call_timing=timing)


def run_tests_step(step_id="tool-2-run_tests", timing=None, cpu=None, **ticks):
    events = completed(step_id, **{"submitted": SUBMITTED_NS} | ticks)
    if cpu is not None:
        *earlier, terminal = events
        payload = terminal.model_dump(mode="json") | {"cpu_seconds": cpu, "cpu_scope": "process"}
        events = [*earlier, StepEvent.model_validate(payload)]
    return events if timing is None else timed(events, test_run_timing=timing)


def search(step_id="tool-1-search_docs", timing=None, **ticks):
    events = completed(step_id, step_type="retrieval", **{"submitted": SUBMITTED_NS} | ticks)
    return events if timing is None else timed(events, retrieval_timing=timing)


def rows_of(events, samples=()):
    return {row.step_id: row for row in compute_feature_rows_v5(events, samples, 0.25).rows}


def values(row, names):
    return tuple(getattr(row.features, name) for name in names)


def ticks(step_number):
    """Ticks of the n-th of consecutive 2 s steps, each submitted 0.5 s before it starts."""
    start = START_NS + step_number * 3 * SECOND_NS
    return {
        "submitted": start - SECOND_NS // 2,
        "started": start,
        "finished": start + 2 * SECOND_NS,
    }


def test_v5_appends_the_37_study_inputs_to_v3_in_order():
    assert FEATURE_VERSION_V5 == "step-features-v5"
    assert FEATURE_NAMES_V5[: len(FEATURE_NAMES_V3)] == FEATURE_NAMES_V3
    assert FEATURE_NAMES_V5[len(FEATURE_NAMES_V3) :] == TIMING_FEATURES
    assert [len(family) for family in (MODEL_FEATURES, GPU_FEATURES, GAP_FEATURES)] == [11, 5, 1]
    assert len(TEST_FEATURES + RETRIEVAL_FEATURES) == 8
    assert [len(HOST_PSI_FEATURES), len(RUN_RATIO_FEATURES), len(TIMING_FEATURES)] == [5, 7, 37]


def test_a_model_call_reads_its_own_terminal_event_timing():
    row = rows_of(model_call(timing=MODEL_TIMING))["model-call-1"]
    assert row.feature_version == "step-features-v5"
    assert values(row, MODEL_FEATURES) == (
        1.0 / 40,
        0.25 / 500,
        0.01,
        0.04,
        0.2,
        0.4,
        pytest.approx(1.05),
        0.1,
        40,
        500,
        2.0 - 1.5,
    )


def test_model_values_are_null_without_a_timing_never_zero():
    # Every journal before agent-runner-v8 that was not backfilled.
    row = rows_of(model_call())["model-call-1"]
    assert all(value is None for value in values(row, MODEL_FEATURES))


def test_zero_tokens_and_missing_server_values_give_nulls():
    # A failed call carries only what the runner measured (ADR 0024), here its wall time.
    timing = dict.fromkeys(MODEL_TIMING) | {"client_wall_seconds": 0.5, "output_tokens": 0}
    timing |= {"output_eval_seconds": 0.0}
    row = rows_of(model_call(timing=timing))["model-call-1"]
    features = dict(zip(MODEL_FEATURES, values(row, MODEL_FEATURES), strict=True))
    assert features.pop("model_output_tokens") == 0  # a measured zero count stays zero
    assert features.pop("model_runner_overhead_seconds") == 1.5
    assert all(value is None for value in features.values()), features


def test_the_first_output_to_last_chunk_difference_may_be_negative():
    timing = MODEL_TIMING | {"time_to_last_chunk_seconds": 0.3}
    row = rows_of(model_call(timing=timing))["model-call-1"]
    assert row.features.model_first_output_to_last_chunk_seconds == pytest.approx(-0.1)


def test_a_test_run_reads_its_subprocess_and_reported_timing():
    timing = {"subprocess_wall_seconds": 0.8, "reported_test_seconds": 0.2}
    row = rows_of(run_tests_step(timing=timing, cpu=0.4))["tool-2-run_tests"]
    assert values(row, TEST_FEATURES) == (0.8, pytest.approx(0.6), 0.5, pytest.approx(1.2))
    assert all(value is None for value in values(row, RETRIEVAL_FEATURES))


def test_test_values_are_null_when_an_operand_is_missing_or_the_wall_is_zero():
    no_report = {"subprocess_wall_seconds": 0.8, "reported_test_seconds": None}
    row = rows_of(run_tests_step(timing=no_report))["tool-2-run_tests"]
    assert values(row, TEST_FEATURES) == (0.8, None, None, pytest.approx(1.2))
    zero = {"subprocess_wall_seconds": 0.0, "reported_test_seconds": 0.0}
    row = rows_of(run_tests_step(timing=zero, cpu=0.4))["tool-2-run_tests"]
    assert row.features.test_cpu_seconds_per_wall_second is None


def test_a_retrieval_reads_its_service_timing():
    timing = {"service_wall_seconds": 0.5, "service_thread_cpu_seconds": 0.25}
    row = rows_of(search(timing=timing))["tool-1-search_docs"]
    assert values(row, RETRIEVAL_FEATURES) == (0.5, 0.25, 0.5, 1.5)
    zero = {"service_wall_seconds": 0.0, "service_thread_cpu_seconds": 0.0}
    row = rows_of(search(timing=zero))["tool-1-search_docs"]
    assert row.features.retrieval_cpu_seconds_per_wall_second is None


def test_gpu_gauges_cover_the_window_with_a_quarter_second_margin():
    readings = [
        gpu(START_NS - 2 * QUARTER_NS, 99.0),  # before the window
        gpu(START_NS - QUARTER_NS, 10.0),  # exactly at its start
        gpu(2 * SECOND_NS, 30.0),
        gpu(FINISH_NS + QUARTER_NS, 50.0),  # exactly at its end
        gpu(FINISH_NS + 2 * QUARTER_NS, 99.0),  # after it
        gpu(2 * SECOND_NS, 1500.0, SM_CLOCK),
        gpu(2 * SECOND_NS, 60.0, POWER),
        gpu(2 * SECOND_NS, 20.0, MEMORY),
    ]
    row = rows_of(model_call(), readings)["model-call-1"]
    assert values(row, GPU_FEATURES) == (30.0, 50.0, 1500.0, 60.0, 20.0)
    assert row.context_sample_ids[:3] == [r.sample_id for r in readings[1:4]]


def test_a_gpu_window_without_readings_takes_the_latest_before_it():
    readings = [gpu(0, 15.0), gpu(QUARTER_NS, 25.0), gpu(10 * SECOND_NS, 99.0)]
    row = rows_of(model_call(), readings)["model-call-1"]
    assert row.features.gpu_utilization_mean_percent == 25.0
    assert row.features.gpu_utilization_max_percent == 25.0
    # Nothing at or before the window: null, not zero.
    later = rows_of(model_call(), [gpu(10 * SECOND_NS, 99.0)])["model-call-1"]
    assert later.features.gpu_utilization_mean_percent is None


def test_a_reading_older_than_a_second_before_its_window_is_missing_not_stale():
    """A sampler gap must not present an old reading as the step's context (MAX_READING_AGE_NS)."""
    start, finish = 5 * SECOND_NS, 6 * SECOND_NS
    low = start - QUARTER_NS  # the GPU window's start
    step = model_call(submitted=start - QUARTER_NS, started=start, finished=finish)
    fresh = rows_of(step, [gpu(low - SECOND_NS, 40.0), avg10(start - SECOND_NS, 3.0)])
    assert fresh["model-call-1"].features.gpu_utilization_mean_percent == 40.0
    assert fresh["model-call-1"].features.host_psi_avg10_before_start == 3.0
    old_gpu, old_avg10 = gpu(low - SECOND_NS - 1, 40.0), avg10(start - SECOND_NS - 1, 3.0)
    stale = rows_of(step, [old_gpu, old_avg10])["model-call-1"]
    assert stale.features.gpu_utilization_mean_percent is None
    assert stale.features.host_psi_avg10_before_start is None
    assert stale.features.host_psi_avg10_change_since_run_start is None
    # The avg10 maximum's window starts a second before the step, so that reading is fresh
    # for it; the stale GPU reading enters no feature.
    assert stale.features.host_psi_avg10_max == 3.0
    assert stale.context_sample_ids == [old_avg10.sample_id]


def test_unmeasured_gpu_readings_are_skipped_and_ambiguous_streams_give_nothing():
    readings = [gpu(2 * SECOND_NS, None, availability="unavailable"), gpu(QUARTER_NS, 7.0)]
    row = rows_of(model_call(), readings)["model-call-1"]
    assert row.features.gpu_utilization_mean_percent == 7.0
    two_gpus = [gpu(2 * SECOND_NS, 10.0), gpu(2 * SECOND_NS, 90.0, target=("gpu-2", "nvidia-nvml"))]
    row = rows_of(model_call(), two_gpus)["model-call-1"]
    assert all(value is None for value in values(row, GPU_FEATURES))


def test_host_psi_brackets_peaks_and_avg10_readings():
    start, finish = 3 * SECOND_NS, 5 * SECOND_NS
    totals = [
        counter(start - 2 * SECOND_NS, 0.0),
        counter(start - SECOND_NS, 100_000.0),  # latest at or before start - 1 s
        counter(start, 300_000.0),  # earliest at or after the start
        counter(start + SECOND_NS, 1_100_000.0),  # 0.8 stall over this second: the peak
        counter(finish + SECOND_NS, 1_200_000.0),  # its interval reaches into the window
        counter(finish + 3 * SECOND_NS, 1_300_000.0),  # outside the peak window
    ]
    pressures = [avg10(0, 2.0), avg10(start, 12.0), avg10(start + SECOND_NS, 30.0)]
    step = run_tests_step(submitted=start - SECOND_NS // 2, started=start, finished=finish)
    row = rows_of(step, totals + pressures)["tool-2-run_tests"]
    assert values(row, HOST_PSI_FEATURES) == (
        pytest.approx(0.2),
        pytest.approx(0.8),
        12.0,
        30.0,
        10.0,
    )


def test_a_decreasing_psi_total_gives_no_stall_fraction():
    totals = [counter(START_NS - SECOND_NS, 500_000.0), counter(START_NS, 100.0)]
    row = rows_of(run_tests_step(), totals)["tool-2-run_tests"]
    assert row.features.host_psi_stall_fraction_before_start is None
    assert row.features.host_psi_peak_stall_fraction is None


def test_without_context_readings_every_context_value_is_null():
    row = rows_of(run_tests_step())["tool-2-run_tests"]
    assert all(v is None for v in values(row, (*GPU_FEATURES, *HOST_PSI_FEATURES)))
    assert row.context_sample_ids == []


def test_the_gap_and_ratios_read_only_earlier_steps_of_the_history():
    first = model_call("model-call-1", timing=MODEL_TIMING, **ticks(0))
    slower = MODEL_TIMING | {
        "output_eval_seconds": 2.0,
        "request_tick_ns": ticks(1)["started"] + SECOND_NS // 10,
    }
    second = model_call("model-call-2", timing=slower, **ticks(1))
    rows = rows_of(first + second)
    assert all(
        v is None for v in values(rows["model-call-1"], (*GAP_FEATURES, *RUN_RATIO_FEATURES))
    )
    assert rows["model-call-1"].history_step_count == 0
    assert rows["model-call-1"].history_sha256 == EMPTY_HISTORY_SHA256
    later = rows["model-call-2"]
    # Submitted 0.5 s before its start, 1 s after the first call finished.
    assert later.features.previous_step_gap_seconds == 0.5
    assert later.features.model_output_seconds_per_token_to_run_median == 2.0
    assert later.features.model_prompt_seconds_per_token_to_run_median == 1.0
    assert later.features.execution_seconds_to_run_median == 1.0
    assert later.history_step_count == 1
    assert later.history_sha256 == history_digest(["model-call-1"])


def test_execution_ratios_compare_steps_of_the_same_type_and_prefix_only():
    call = model_call("model-call-1", **ticks(0))
    read = completed("tool-1-read_file", **ticks(1))
    rows = rows_of(call + read)
    assert rows["tool-1-read_file"].features.execution_seconds_to_run_median is None
    assert rows["tool-1-read_file"].features.previous_step_gap_seconds == 0.5


def test_a_zero_median_gives_null_never_an_infinite_ratio():
    zero_load = MODEL_TIMING | {"server_load_seconds": 0.0}
    first = model_call("model-call-1", timing=zero_load, **ticks(0))
    timing = MODEL_TIMING | {"request_tick_ns": ticks(1)["started"]}
    second = model_call("model-call-2", timing=timing, **ticks(1))
    later = rows_of(first + second)["model-call-2"]
    assert later.features.model_server_load_seconds_to_run_median is None
    assert all(math.isfinite(v) for v in values(later, RUN_RATIO_FEATURES) if v is not None)


def test_cancelled_unexecuted_and_other_steps_are_not_history():
    root = completed("root", step_type="other", **ticks(0))
    cancelled = [
        event("model-call-0", 0, "queued", step_type="model_call", submitted=0),
        event("model-call-0", 1, "cancelled", step_type="model_call", submitted=0),
    ]
    call = model_call("model-call-1", timing=MODEL_TIMING)
    rows = rows_of(root + cancelled + call)
    assert rows["model-call-1"].history_step_count == 0
    assert rows["model-call-1"].features.previous_step_gap_seconds is None
    # A step that never executed has no v5 value and no lineage.
    unexecuted = rows["model-call-0"]
    assert all(v is None for v in values(unexecuted, TIMING_FEATURES))
    assert unexecuted.history_step_count == 0 and unexecuted.context_sample_ids == []
    assert unexecuted.history_sha256 == EMPTY_HISTORY_SHA256


def test_v5_keeps_every_v3_value_and_lineage():
    events = model_call(timing=MODEL_TIMING) + run_tests_step(**ticks(1))
    samples = [counter(START_NS - SECOND_NS, 0.0), counter(FINISH_NS, 400_000.0)]
    v3 = {row.step_id: row for row in compute_feature_rows_v3(events, samples, 0.25).rows}
    for step_id, row in rows_of(events, samples).items():
        assert (
            row.features.model_dump(include=set(FEATURE_NAMES_V3))
            == v3[step_id].features.model_dump()
        )
        assert row.counter_sample_ids == v3[step_id].counter_sample_ids
        assert row.source_event_ids == v3[step_id].source_event_ids


def test_a_live_row_waits_for_a_reading_past_its_window_end():
    near = [gpu(FINISH_NS + QUARTER_NS // 2, 40.0)]
    computed = compute_feature_rows_v5(model_call(), near, 0.25)
    assert computed.open_bracket_step_ids == ["model-call-1"]
    closing = near + [gpu(FINISH_NS + QUARTER_NS, 45.0)]
    assert compute_feature_rows_v5(model_call(), closing, 0.25).open_bracket_step_ids == []


def test_a_live_row_waits_for_an_earlier_step_that_has_not_ended():
    running = [
        event("model-call-1", 0, "queued", step_type="model_call", submitted=0),
        event("model-call-1", 1, "running", step_type="model_call", submitted=0),
    ]
    later = run_tests_step(**ticks(1))
    computed = compute_feature_rows_v5(running + later, [], 0.25)
    assert computed.incomplete_step_ids == ["model-call-1"]
    assert computed.open_bracket_step_ids == ["tool-2-run_tests"]
    # A step submitted after it does not hold an earlier one back.
    earlier = run_tests_step(**ticks(0))
    after = [
        event("model-call-9", 0, "queued", step_type="model_call", submitted=ticks(5)["submitted"])
    ]
    assert compute_feature_rows_v5(earlier + after, [], 0.25).open_bracket_step_ids == []


def test_one_steps_row_is_computed_from_the_whole_run():
    first = model_call("model-call-1", timing=MODEL_TIMING, **ticks(0))
    second = run_tests_step(**ticks(1))
    row = compute_feature_row_v5(first + second, [], 0.25, step_id="tool-2-run_tests")
    assert row.history_step_count == 1
    assert row.history_sha256 == history_digest(["model-call-1"])
    running = [event("tool-9", 0, "queued")]
    with pytest.raises(IncompleteStepError):
        compute_feature_row_v5(first + running, [], 0.25, step_id="tool-9")


def test_a_row_refuses_values_of_another_step_type():
    row = rows_of(
        run_tests_step(timing={"subprocess_wall_seconds": 1.0, "reported_test_seconds": 0.5})
    )["tool-2-run_tests"]
    document = row.model_dump()
    document["features"]["model_output_tokens"] = 3
    with pytest.raises(ValidationError, match="does not apply to a tool step"):
        FeatureRowV5.model_validate(document)
    document = row.model_dump()
    document["history_sha256"] = history_digest([row.step_id])
    with pytest.raises(ValidationError, match="empty history's digest"):
        FeatureRowV5.model_validate(document)
    document = row.model_dump()
    document["history_sha256"] = "A" * 64
    with pytest.raises(ValidationError, match="history_sha256"):
        FeatureRowV5.model_validate(document)


def test_a_psi_total_reading_at_the_window_end_still_waits_but_a_gauge_reading_does_not():
    """The peak stall reads the interval that starts at a total exactly at the window's end, so
    that stream is final only once a later total arrives; a gauge reads nothing after the end."""
    end = FINISH_NS + QUARTER_NS
    at_end = [counter(START_NS - SECOND_NS, 0.0), counter(end, 100_000.0)]
    computed = compute_feature_rows_v5(run_tests_step(), at_end, 0.25)
    assert computed.open_bracket_step_ids == ["tool-2-run_tests"]
    later = at_end + [counter(end + 1, 100_000.0)]
    assert compute_feature_rows_v5(run_tests_step(), later, 0.25).open_bracket_step_ids == []
    gauge_at_end = [gpu(end, 40.0)]
    assert compute_feature_rows_v5(model_call(), gauge_at_end, 0.25).open_bracket_step_ids == []


def test_the_peak_stall_reads_the_interval_starting_at_the_window_end():
    end = FINISH_NS + QUARTER_NS
    totals = [
        counter(START_NS - SECOND_NS, 0.0),
        counter(end, 100_000.0),
        counter(end + SECOND_NS, 1_000_000.0),  # 0.9 over the interval starting at the end
        counter(end + 2 * SECOND_NS, 2_000_000.0),  # 1.0, but it starts after the window
    ]
    row = rows_of(run_tests_step(), totals)["tool-2-run_tests"]
    assert row.features.host_psi_peak_stall_fraction == pytest.approx(0.9)


def test_a_step_that_never_executed_or_an_other_step_does_not_wait_for_readings():
    """Neither reads a context reading, so a stream still short of its window holds neither."""
    cancelled = [
        event("model-call-0", 0, "queued", step_type="model_call", submitted=0),
        event("model-call-0", 1, "cancelled", step_type="model_call", submitted=0),
    ]
    root = completed("root", step_type="other")
    short = [gpu(START_NS, 40.0), counter(START_NS, 0.0), avg10(START_NS, 5.0)]
    computed = compute_feature_rows_v5(cancelled + root, short, 0.25)
    assert {row.step_id for row in computed.rows} == {"model-call-0", "root"}
    # Each waits only as its step-features-v3 row does: the root's v2 counter brackets.
    v3 = compute_feature_rows_v3(cancelled + root, short, 0.25)
    assert computed.open_bracket_step_ids == v3.open_bracket_step_ids == ["root"]
    gauges_only = compute_feature_rows_v5(cancelled + root, short[:1], 0.25)
    assert gauges_only.open_bracket_step_ids == []
    for row in computed.rows:
        assert all(v is None for v in values(row, TIMING_FEATURES))
        assert row.context_sample_ids == [] and row.history_step_count == 0


def test_a_row_of_an_other_step_refuses_v5_values():
    row = rows_of(completed("root", step_type="other"))["root"]
    document = row.model_dump()
    document["features"]["previous_step_gap_seconds"] = 1.0
    with pytest.raises(ValidationError, match="has no v5 feature"):
        FeatureRowV5.model_validate(document)


def test_histories_are_per_clock_and_never_subtract_ticks_of_another_clock():
    first = model_call("model-call-1", timing=MODEL_TIMING, **ticks(0))
    other_clock = MODEL_TIMING | {"request_tick_ns": ticks(1)["started"] + SECOND_NS // 10}
    elsewhere = timed(
        completed("model-call-2", step_type="model_call", clock="clock-2", **ticks(1)),
        model_call_timing=other_clock,
    )
    third_timing = MODEL_TIMING | {"request_tick_ns": ticks(2)["started"] + SECOND_NS // 10}
    third = model_call("model-call-3", timing=third_timing, **ticks(2))
    rows = rows_of(first + elsewhere + third)
    # The only step on clock-2 has no earlier step on its clock: no gap, no ratio, no history.
    lone = rows["model-call-2"]
    assert all(v is None for v in values(lone, (*GAP_FEATURES, *RUN_RATIO_FEATURES)))
    assert lone.history_step_count == 0 and lone.history_sha256 == EMPTY_HISTORY_SHA256
    # On clock-1 the third call follows the first, submitted 3.5 s after the first finished.
    later = rows["model-call-3"]
    assert later.features.previous_step_gap_seconds == 3.5
    assert later.history_step_count == 1
    assert later.history_sha256 == history_digest(["model-call-1"])


def test_a_step_on_another_clock_that_has_not_ended_does_not_hold_a_row_back():
    running = [
        event("model-call-1", 0, "queued", step_type="model_call", clock="clock-2", submitted=0),
        event("model-call-1", 1, "running", step_type="model_call", clock="clock-2", submitted=0),
    ]
    later = run_tests_step(**ticks(1))
    assert compute_feature_rows_v5(running + later, [], 0.25).open_bracket_step_ids == []


def test_wanted_rows_are_identical_to_the_whole_runs_rows():
    events = (
        model_call("model-call-1", timing=MODEL_TIMING, **ticks(0))
        + run_tests_step("tool-2-run_tests", **ticks(1))
        + model_call(
            "model-call-3",
            timing=MODEL_TIMING | {"request_tick_ns": ticks(2)["started"]},
            **ticks(2),
        )
        + completed("root", step_type="other", **ticks(0))
    )
    samples = [counter(START_NS - SECOND_NS, 0.0), counter(20 * SECOND_NS, 400_000.0)]
    whole = compute_feature_rows_v5(events, samples, 0.25)
    for wanted in (["model-call-3"], ["tool-2-run_tests", "root"], []):
        part = compute_feature_rows_v5(events, samples, 0.25, step_ids=wanted)
        assert [row.step_id for row in part.rows] == [
            row.step_id for row in whole.rows if row.step_id in wanted
        ]
        assert part == whole.only(wanted)


def test_an_earlier_submission_ingested_late_changes_the_later_rows_history_digest():
    """A row scored before an earlier-submitted step arrived cannot wait for it; its recorded
    history count and digest change once that step is ingested, which the close audit compares."""
    earlier = model_call("model-call-1", timing=MODEL_TIMING, **ticks(0))
    later = run_tests_step(**ticks(1))
    before = rows_of(later)["tool-2-run_tests"]
    after = rows_of(earlier + later)["tool-2-run_tests"]
    assert (before.history_step_count, before.history_sha256) == (0, EMPTY_HISTORY_SHA256)
    assert (after.history_step_count, after.history_sha256) == (
        1,
        history_digest(["model-call-1"]),
    )
