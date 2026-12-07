"""Synthetic live fixtures joined from isolated PostgreSQL history into step-features-v2, -v3
and -v5 rows."""

from uuid import UUID, uuid4

import pytest
from agentwatch_features.live_v5 import EMPTY_HISTORY_SHA256, history_digest
from agentwatch_worker.live_features import live_feature_rows
from agentwatch_worker.live_store import MissingRunError
from test_live_api import change, event, post, sample

THROTTLED = {"metric": "cpu.cgroup.throttled_usec.v1", "unit": "microseconds"}
HOST_PSI_TOTAL = {"metric": "cpu.psi.some.total_usec.v1", "unit": "microseconds"}
CGROUP_USAGE = {"metric": "cpu.cgroup.usage_usec.v1", "unit": "microseconds"}
MODEL_CALL = {
    "step_id": "model-1",
    "step_type": "model_call",
    "resource_id": "model-server",
    "service_id": "ollama",
}
INTERVAL_SECONDS = 5e-9  # fixture ticks are nanoseconds: a 10 ns window holds two intervals


@pytest.fixture
def two_clock_run(client, registration):
    registration["clock_ids"] = ["fixture-clock", "other-clock"]
    response = client.post("/v1/live/runs", json=registration)
    assert response.status_code == 201
    return response.json()["run_id"]


def rows_for(client, run_id):
    return live_feature_rows(client.app.state.store, UUID(run_id), INTERVAL_SECONDS)


def test_applied_steps_join_samples_in_their_half_open_window(client, two_clock_run):
    run = two_clock_run
    inside = [
        sample(run, tick_ns=10, value=0),
        sample(run, tick_ns=15, value=35.5),
        sample(run, tick_ns=10, value=100, **THROTTLED),
        sample(run, tick_ns=15, value=160, **THROTTLED),
    ]
    outside = [
        sample(run, tick_ns=20, value=99),  # exactly at finish: excluded
        sample(run, tick_ns=12, value=98, clock_id="other-clock"),  # no clock mapping
    ]
    steps = [event(run), event(run, 1, "running"), event(run, 2, "completed")]
    assert post(client, run, *steps, *inside, *outside).status_code == 200
    assert post(client, run, *inside).json()["added"] == 0  # exact retries

    result = rows_for(client, run)

    assert result.incomplete_step_ids == []
    [row] = result.rows
    assert row.run_id == UUID(run)
    assert row.source_event_ids == [UUID(e["event_id"]) for e in steps]
    assert sorted(row.source_sample_ids) == sorted(UUID(s["sample_id"]) for s in inside)
    assert row.telemetry.status == "present"
    assert row.telemetry.sample_count == 2
    assert row.telemetry.coverage == 1.0
    assert row.features.cpu_pressure_max_avg10 == 35.5
    assert row.features.cgroup_throttled_usec_delta == 60.0
    assert row.features.execution_seconds == 1e-8


def test_pending_revisions_never_shape_a_window(client, live):
    early_terminal = event(live, 2, "completed", step_id="tool-2")
    records = [event(live), event(live, 1, "running"), event(live, 2, "completed")]
    assert post(client, live, *records, event(live, step_id="tool-2"), early_terminal).json()[
        "gaps"
    ]
    assert post(client, live, sample(live, tick_ns=10)).status_code == 200

    result = rows_for(client, live)

    assert [row.step_id for row in result.rows] == ["tool-1"]
    assert result.incomplete_step_ids == ["tool-2"]


def test_late_samples_after_run_completion_join_their_step(client, live):
    steps = [event(live), event(live, 1, "running"), event(live, 2, "completed")]
    assert post(client, live, *steps).status_code == 200
    assert change(client, live, "running", 0).status_code == 200
    assert change(client, live, "completed", 1).status_code == 200
    assert rows_for(client, live).rows[0].telemetry.status == "empty"

    assert post(client, live, sample(live, tick_ns=12, value=7)).status_code == 200

    [row] = rows_for(client, live).rows
    assert row.telemetry.status == "present"
    assert row.features.cpu_pressure_max_avg10 == 7.0


def test_unavailable_history_is_not_an_empty_feature_set(client):
    with pytest.raises(MissingRunError):
        live_feature_rows(client.app.state.store, uuid4(), INTERVAL_SECONDS)


@pytest.fixture
def model_run(client, registration):
    registration["resources"].append(
        {"resource_id": "model-server", "service_id": "ollama", "resource_class": "inference"}
    )
    response = client.post("/v1/live/runs", json=registration)
    assert response.status_code == 201
    return response.json()["run_id"]


def test_v2_counters_bracket_a_model_call_from_the_tool_hosts_readings(client, model_run):
    run = model_run
    steps = [
        event(run, **MODEL_CALL),
        event(run, 1, "running", **MODEL_CALL),
        event(run, 2, "completed", **MODEL_CALL),
    ]
    # The model call runs 10-20 ns; the tool host's counters are read at 8 and 22 ns.
    counters = [
        sample(run, tick_ns=8, value=1000, **HOST_PSI_TOTAL),
        sample(run, tick_ns=22, value=1000.007, **HOST_PSI_TOTAL),
        sample(run, tick_ns=8, value=50, **CGROUP_USAGE),
        sample(run, tick_ns=22, value=50.028, **CGROUP_USAGE),
    ]
    assert post(client, run, *steps, *counters).status_code == 200

    [row] = rows_for(client, run).rows

    assert row.feature_version == "step-features-v2"
    assert row.telemetry.status == "empty"  # v1 joins by resource; the model server has none
    assert row.features.cpu_pressure_available is False
    assert row.features.cpu_psi_stall_fraction == pytest.approx(0.5)  # 7 ns stalled of 14
    assert row.features.cgroup_cpu_usage_rate == pytest.approx(2.0)  # 28 ns of CPU in 14
    assert row.features.cgroup_psi_stall_fraction is None  # never sampled: null, not zero
    assert row.features.cpu_window_seconds == pytest.approx(1.4e-8)
    assert row.counter_sample_ids == [UUID(s["sample_id"]) for s in counters]


def test_a_late_closing_reading_completes_the_bracket(client, live):
    steps = [event(live), event(live, 1, "running"), event(live, 2, "completed")]
    opening = sample(live, tick_ns=10, value=1000, **HOST_PSI_TOTAL)
    assert post(client, live, *steps, opening).status_code == 200
    # Scored now, the step has no closing reading yet: the counter features are missing.
    early_rows = rows_for(client, live)
    [early] = early_rows.rows
    assert early.features.cpu_psi_stall_fraction is None and early.counter_sample_ids == []
    assert early_rows.open_bracket_step_ids == ["tool-1"]  # its bracket can still close

    assert post(client, live, sample(live, tick_ns=25, value=1000.003, **HOST_PSI_TOTAL)).json()

    late_rows = rows_for(client, live)
    assert late_rows.open_bracket_step_ids == []
    [late] = late_rows.rows
    assert late.features.cpu_psi_stall_fraction == pytest.approx(0.2)
    assert late.features.cpu_window_seconds == pytest.approx(1.5e-8)


SERVER_TARGET = {
    "resource_id": "model-server",
    "service_id": "ollama",
    "resource_class": "inference",
}
SERVER_SOME = {"metric": "inference.server_cgroup.cpu.psi.some.total_usec.v1", **SERVER_TARGET}
SERVER_FULL = {"metric": "inference.server_cgroup.cpu.psi.full.total_usec.v1", **SERVER_TARGET}
SERVER_READ = {"metric": "inference.server_cgroup.read_seconds.v1", "unit": "seconds"}


def model_call_with_server_readings(run: str) -> list[dict]:
    """A 10-20 ns model call whose server cgroup was read at 8 and 22 ns, each read 0.5 ns long
    (1 ns of reading in a 14 ns span, within the 10% read-share bound)."""
    steps = [
        event(run, **MODEL_CALL),
        event(run, 1, "running", **MODEL_CALL),
        event(run, 2, "completed", **MODEL_CALL),
    ]
    readings = [
        sample(run, tick_ns=8, value=1000, unit="microseconds", **SERVER_SOME),
        sample(run, tick_ns=22, value=1000.007, unit="microseconds", **SERVER_SOME),
        sample(run, tick_ns=8, value=400, unit="microseconds", **SERVER_FULL),
        sample(run, tick_ns=22, value=400.0014, unit="microseconds", **SERVER_FULL),
        sample(run, tick_ns=8, value=5e-10, **SERVER_TARGET, **SERVER_READ),
        sample(run, tick_ns=22, value=5e-10, **SERVER_TARGET, **SERVER_READ),
    ]
    return [*steps, *readings]


def test_v3_rows_add_the_model_server_stall_from_the_calls_edge_readings(client, model_run):
    records = model_call_with_server_readings(model_run)
    assert post(client, model_run, *records).status_code == 200
    store, run_id = client.app.state.store, UUID(model_run)

    [v2] = live_feature_rows(store, run_id, INTERVAL_SECONDS).rows
    [v3] = live_feature_rows(
        store, run_id, INTERVAL_SECONDS, feature_version="step-features-v3"
    ).rows

    assert (v2.feature_version, v3.feature_version) == ("step-features-v2", "step-features-v3")
    # Every v2 feature is unchanged; the server readings are v3's alone.
    assert v3.features.model_dump(include=set(type(v2.features).model_fields)) == (
        v2.features.model_dump()
    )
    assert v3.features.model_server_psi_stall_fraction == pytest.approx(0.5)  # 7 ns of 14
    assert v3.features.model_server_psi_full_stall_fraction == pytest.approx(0.1)  # 1.4 of 14
    readings = [r for r in records if r["record_type"] == "resource_sample"]
    assert set(v3.model_server_sample_ids) == {UUID(r["sample_id"]) for r in readings}


def test_v3_rows_without_server_readings_keep_them_null(client, model_run):
    steps = model_call_with_server_readings(model_run)[:3]
    assert post(client, model_run, *steps).status_code == 200

    [row] = live_feature_rows(
        client.app.state.store,
        UUID(model_run),
        INTERVAL_SECONDS,
        feature_version="step-features-v3",
    ).rows

    assert row.features.model_server_psi_stall_fraction is None  # never read: null, not zero
    assert row.features.model_server_psi_full_stall_fraction is None
    assert row.model_server_sample_ids == []


def model_call_timing(**changes: object) -> dict:
    """An invented ADR 0024 timing for the 10-20 ns fixture model call: requested at 11 ns,
    8 ns of client wall time around a 7 ns server total."""
    return {
        "prompt_tokens": 10,
        "output_tokens": 4,
        "prompt_eval_seconds": 2e-9,
        "output_eval_seconds": 4e-9,
        "server_load_seconds": 0.0,
        "server_total_seconds": 7e-9,
        "server_unattributed_seconds": 1e-9,
        "client_wall_seconds": 8e-9,
        "client_outside_server_seconds": 1e-9,
        "request_tick_ns": 11,
        "time_to_first_output_seconds": 3e-9,
        "time_to_last_chunk_seconds": 7e-9,
    } | changes


def timed_model_call(run: str, step_id: str = "model-1", offset_ns: int = 0) -> list[dict]:
    """A model call's lifecycle shifted by offset_ns, its terminal event carrying the timing."""
    call = MODEL_CALL | {"step_id": step_id}
    ticks = {
        "submitted_tick_ns": offset_ns,
        "started_tick_ns": 10 + offset_ns,
    }
    return [
        event(run, **call, submitted_tick_ns=offset_ns),
        event(run, 1, "running", **call, **ticks),
        event(
            run,
            2,
            "completed",
            **call,
            **ticks,
            finished_tick_ns=20 + offset_ns,
            model_call_timing=model_call_timing(request_tick_ns=11 + offset_ns),
        ),
    ]


def test_v5_rows_add_the_carried_model_call_timing(client, model_run):
    records = model_call_with_server_readings(model_run)
    terminal = records[2] | {"model_call_timing": model_call_timing()}
    assert post(client, model_run, *records[:2], terminal, *records[3:]).status_code == 200
    store, run_id = client.app.state.store, UUID(model_run)

    [v3] = live_feature_rows(
        store, run_id, INTERVAL_SECONDS, feature_version="step-features-v3"
    ).rows
    v5_rows = live_feature_rows(store, run_id, INTERVAL_SECONDS, feature_version="step-features-v5")
    [v5] = v5_rows.rows

    assert v5.feature_version == "step-features-v5"
    # Every v3 feature and lineage is unchanged; the timings are v5's alone.
    assert v5.features.model_dump(include=set(type(v3.features).model_fields)) == (
        v3.features.model_dump()
    )
    assert v5.model_server_sample_ids == v3.model_server_sample_ids
    features = v5.features
    assert features.model_output_tokens == 4 and features.model_prompt_tokens == 10
    assert features.model_output_seconds_per_token == pytest.approx(1e-9)
    assert features.model_prompt_seconds_per_token == pytest.approx(2e-10)
    assert features.model_request_offset_seconds == pytest.approx(1e-9)
    assert features.model_first_output_to_last_chunk_seconds == pytest.approx(4e-9)
    assert features.model_runner_overhead_seconds == pytest.approx(2e-9)  # 10 ns - 8 ns
    # Not a test run or a retrieval, and no GPU reading: null, never zero.
    assert features.test_subprocess_wall_seconds is None
    assert features.retrieval_service_wall_seconds is None
    assert features.gpu_utilization_mean_percent is None
    # The first step of its run has no earlier step.
    assert features.previous_step_gap_seconds is None
    assert (v5.history_step_count, v5.history_sha256) == (0, EMPTY_HISTORY_SHA256)
    assert v5_rows.open_bracket_step_ids == []


def test_v5_rows_without_timings_keep_them_null(client, model_run):
    steps = model_call_with_server_readings(model_run)[:3]
    assert post(client, model_run, *steps).status_code == 200

    [row] = live_feature_rows(
        client.app.state.store,
        UUID(model_run),
        INTERVAL_SECONDS,
        feature_version="step-features-v5",
    ).rows

    assert row.features.model_output_tokens is None  # never reported: null, not zero
    assert row.features.model_output_seconds_per_token is None
    assert row.features.model_runner_overhead_seconds is None


def test_v5_rows_of_selected_steps_read_the_whole_runs_history(client, model_run):
    """A pass that computes only the pending steps still reads the run's earlier steps, so
    the gap and the within-run ratios are those of the whole run."""
    first = timed_model_call(model_run, "model-1")
    second = timed_model_call(model_run, "model-2", offset_ns=30)
    assert post(client, model_run, *first, *second).status_code == 200
    store, run_id = client.app.state.store, UUID(model_run)

    whole = live_feature_rows(store, run_id, INTERVAL_SECONDS, feature_version="step-features-v5")
    selected = live_feature_rows(
        store,
        run_id,
        INTERVAL_SECONDS,
        step_ids=["model-2"],
        feature_version="step-features-v5",
    )

    [row] = selected.rows
    assert row == next(r for r in whole.rows if r.step_id == "model-2")
    assert (row.history_step_count, row.history_sha256) == (1, history_digest(["model-1"]))
    assert row.features.previous_step_gap_seconds == pytest.approx(1e-8)  # 30 ns - 20 ns
    # The same per-token time as the earlier call: a ratio of one.
    assert row.features.model_output_seconds_per_token_to_run_median == pytest.approx(1.0)
    assert row.features.execution_seconds_to_run_median == pytest.approx(1.0)


def test_an_unknown_feature_version_is_refused_before_reading_the_run(client, live):
    with pytest.raises(ValueError, match="no live feature definition 'step-features-v9'"):
        live_feature_rows(
            client.app.state.store, UUID(live), INTERVAL_SECONDS, feature_version="step-features-v9"
        )
