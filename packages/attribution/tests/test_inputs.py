import math

import pytest
from agentwatch_attribution.inputs import (
    INPUTS_BY_FEATURE_VERSION,
    MODEL_INPUTS,
    MODEL_INPUTS_V2,
    MODEL_INPUTS_V3,
    MODEL_INPUTS_V5,
    FeatureError,
    feature_matrix,
    feature_version_of,
)

CONTRACT_ORDER = (
    "queue_seconds",
    "execution_seconds",
    "duration_seconds",
    "cpu_seconds",
    "queue_fraction",
    "workload_iterations",
    "tests_per_step",
    "worker_capacity",
    "cpu_pressure_max_avg10",
    "cpu_pressure_available",
    "cgroup_throttled_usec_delta",
    "cgroup_available",
    "telemetry_sample_count",
    "telemetry_coverage",
    # steps-v1.4, step-features-v2 (ADR 0020): appended, so the first 14 keep their positions
    "cpu_psi_stall_fraction",
    "cgroup_psi_stall_fraction",
    "cgroup_cpu_usage_rate",
    "cpu_window_seconds",
    # steps-v1.5, step-features-v3 (ADR 0022): appended, so the first 18 keep their positions
    "model_server_psi_stall_fraction",
    "model_server_psi_full_stall_fraction",
    # steps-v1.7, step-features-v5 (ADR 0025): appended, so the first 20 keep their positions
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
    "gpu_utilization_mean_percent",
    "gpu_utilization_max_percent",
    "gpu_sm_clock_mean_mhz",
    "gpu_power_mean_watts",
    "gpu_memory_utilization_mean_percent",
    "previous_step_gap_seconds",
    "test_subprocess_wall_seconds",
    "test_startup_seconds",
    "test_cpu_seconds_per_wall_second",
    "test_outside_subprocess_seconds",
    "retrieval_service_wall_seconds",
    "retrieval_service_cpu_seconds",
    "retrieval_cpu_seconds_per_wall_second",
    "retrieval_outside_service_seconds",
    "host_psi_stall_fraction_before_start",
    "host_psi_peak_stall_fraction",
    "host_psi_avg10_before_start",
    "host_psi_avg10_max",
    "host_psi_avg10_change_since_run_start",
    "model_output_seconds_per_token_to_run_median",
    "model_prompt_seconds_per_token_to_run_median",
    "model_client_outside_server_seconds_to_run_median",
    "model_server_unattributed_seconds_to_run_median",
    "model_server_load_seconds_to_run_median",
    "test_subprocess_wall_seconds_to_run_median",
    "execution_seconds_to_run_median",
)


def complete_row() -> dict[str, object]:
    """A value for every input of every feature version, numbered in contract order."""
    return {name: float(index + 1) for index, name in enumerate(MODEL_INPUTS_V5)}


def test_none_is_nan_and_zero_stays_zero() -> None:
    row = complete_row() | {"cpu_seconds": None, "queue_seconds": 0.0}
    [values] = feature_matrix([row]).tolist()
    by_name = dict(zip(MODEL_INPUTS, values, strict=True))
    assert math.isnan(by_name["cpu_seconds"])
    assert by_name["queue_seconds"] == 0.0


def test_booleans_encode_as_one_and_zero() -> None:
    row = complete_row() | {"cpu_pressure_available": True, "cgroup_available": False}
    [values] = feature_matrix([row]).tolist()
    by_name = dict(zip(MODEL_INPUTS, values, strict=True))
    assert by_name["cpu_pressure_available"] == 1.0
    assert by_name["cgroup_available"] == 0.0


def test_missing_column_is_refused_by_name() -> None:
    row = {k: v for k, v in complete_row().items() if k != "telemetry_coverage"}
    with pytest.raises(FeatureError, match="telemetry_coverage"):
        feature_matrix([row])


@pytest.mark.parametrize("value", [math.inf, -math.inf, math.nan, "1.5", [1.0]])
def test_non_finite_value_is_refused(value: object) -> None:
    with pytest.raises(FeatureError, match="queue_seconds"):
        feature_matrix([complete_row() | {"queue_seconds": value}])


def test_column_order_is_the_contract_order() -> None:
    assert MODEL_INPUTS_V5 == CONTRACT_ORDER
    [values] = feature_matrix([complete_row()], MODEL_INPUTS_V5).tolist()
    assert values == [float(index + 1) for index in range(len(CONTRACT_ORDER))]


def test_the_v2_inputs_follow_the_step_features_v1_inputs_unchanged() -> None:
    assert len(MODEL_INPUTS_V2) == 18
    assert MODEL_INPUTS_V2 == CONTRACT_ORDER[:18]
    [values] = feature_matrix(
        [complete_row() | {"cpu_window_seconds": None}], MODEL_INPUTS_V2
    ).tolist()
    assert len(values) == 18
    assert math.isnan(values[MODEL_INPUTS_V2.index("cpu_window_seconds")])


def test_the_v3_inputs_follow_the_v2_inputs_unchanged_and_are_the_current_inputs() -> None:
    # step-features-v5's inputs are opt-in (ADR 0025); the model pipeline trains on v3's.
    assert MODEL_INPUTS == MODEL_INPUTS_V3
    assert len(MODEL_INPUTS_V3) == 20
    assert MODEL_INPUTS_V3 == CONTRACT_ORDER[:20]
    assert MODEL_INPUTS_V3[:18] == MODEL_INPUTS_V2
    [values] = feature_matrix(
        [complete_row() | {"model_server_psi_stall_fraction": None}], MODEL_INPUTS_V3
    ).tolist()
    assert len(values) == 20
    assert math.isnan(values[MODEL_INPUTS_V3.index("model_server_psi_stall_fraction")])
    assert values[MODEL_INPUTS_V3.index("model_server_psi_full_stall_fraction")] == 20.0


def test_the_v5_inputs_follow_the_v3_inputs_unchanged() -> None:
    assert len(MODEL_INPUTS_V5) == 57
    assert len(set(MODEL_INPUTS_V5)) == 57
    assert MODEL_INPUTS_V5[:20] == MODEL_INPUTS_V3
    row = complete_row() | {"model_output_tokens": None, "test_startup_seconds": 0.0}
    [values] = feature_matrix([row], MODEL_INPUTS_V5).tolist()
    by_name = dict(zip(MODEL_INPUTS_V5, values, strict=True))
    # A step without a model-call timing stays NaN; a measured zero stays zero.
    assert math.isnan(by_name["model_output_tokens"])
    assert by_name["test_startup_seconds"] == 0.0
    # A signed difference such as the outside-server time keeps its sign.
    [values] = feature_matrix(
        [complete_row() | {"model_client_outside_server_seconds": -0.5}], MODEL_INPUTS_V5
    )
    assert values[MODEL_INPUTS_V5.index("model_client_outside_server_seconds")] == -0.5


def test_each_served_input_list_names_its_feature_version() -> None:
    assert INPUTS_BY_FEATURE_VERSION == {
        "step-features-v2": MODEL_INPUTS_V2,
        "step-features-v3": MODEL_INPUTS_V3,
        "step-features-v5": MODEL_INPUTS_V5,
    }
    assert feature_version_of(MODEL_INPUTS_V2) == "step-features-v2"
    assert feature_version_of(list(MODEL_INPUTS_V3)) == "step-features-v3"
    assert feature_version_of(list(MODEL_INPUTS_V5)) == "step-features-v5"
    # Only an exact list names a version: the step-features-v1 subset, a reordering or a
    # partial timing extension does not.
    assert feature_version_of(MODEL_INPUTS_V2[:14]) is None
    assert feature_version_of(MODEL_INPUTS_V2[::-1]) is None
    assert feature_version_of(MODEL_INPUTS_V5[:40]) is None
