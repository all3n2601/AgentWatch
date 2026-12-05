import math

import pytest
from agentwatch_attribution.inputs import (
    INPUTS_BY_FEATURE_VERSION,
    MODEL_INPUTS,
    MODEL_INPUTS_V2,
    MODEL_INPUTS_V3,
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
)


def complete_row() -> dict[str, object]:
    return {name: float(index + 1) for index, name in enumerate(MODEL_INPUTS)}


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
    assert MODEL_INPUTS == CONTRACT_ORDER
    [values] = feature_matrix([complete_row()]).tolist()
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
    assert MODEL_INPUTS == MODEL_INPUTS_V3
    assert len(MODEL_INPUTS_V3) == 20
    assert MODEL_INPUTS_V3[:18] == MODEL_INPUTS_V2
    [values] = feature_matrix([complete_row() | {"model_server_psi_stall_fraction": None}]).tolist()
    assert math.isnan(values[MODEL_INPUTS.index("model_server_psi_stall_fraction")])
    assert values[MODEL_INPUTS.index("model_server_psi_full_stall_fraction")] == 20.0


def test_each_served_input_list_names_its_feature_version() -> None:
    assert INPUTS_BY_FEATURE_VERSION == {
        "step-features-v2": MODEL_INPUTS_V2,
        "step-features-v3": MODEL_INPUTS_V3,
    }
    assert feature_version_of(MODEL_INPUTS_V2) == "step-features-v2"
    assert feature_version_of(list(MODEL_INPUTS_V3)) == "step-features-v3"
    # Only an exact list names a version: the step-features-v1 subset or a reordering does not.
    assert feature_version_of(MODEL_INPUTS_V2[:14]) is None
    assert feature_version_of(MODEL_INPUTS_V2[::-1]) is None
