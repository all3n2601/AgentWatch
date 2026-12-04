"""Synthetic live fixtures joined from isolated PostgreSQL history into step-features-v2 rows."""

from uuid import UUID, uuid4

import pytest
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
